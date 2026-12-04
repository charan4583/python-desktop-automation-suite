"""Module 6: CSV and Text File Processor backend logic (zero Tkinter dependencies)."""

from __future__ import annotations

import csv
import hashlib
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

from automation_suite.core.exceptions import (
    CollisionError,
    PathSafetyError,
    TaskCancelledError,
    ValidationError,
)
from automation_suite.core.validators import (
    resolve_collision_path,
    validate_filename,
)
from automation_suite.storage.database import ItemStatus, OperationStatus
from automation_suite.utils.logger import get_logger

if TYPE_CHECKING:
    from automation_suite.core.task_manager import TaskContext
    from automation_suite.storage.history_manager import HistoryManager

logger = get_logger("automation.csv_text_processor")

FALLBACK_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


@dataclass(frozen=True)
class ProcessingOptions:
    mode: str = "csv"  # 'csv' | 'text'
    delimiter: str = ","
    remove_empty_rows: bool = True
    remove_duplicates: bool = False
    strip_whitespace: bool = False
    search_query: str = ""
    replace_text: str | None = None
    selected_columns: list[str] | None = None
    encoding: str | None = None


@dataclass
class FileInspection:
    source_path: Path
    mode: str
    encoding_used: str
    total_rows: int
    column_count: int
    headers: list[str] = field(default_factory=list)
    empty_row_count: int = 0
    duplicate_row_count: int = 0
    sample_rows: list[list[str]] = field(default_factory=list)


@dataclass
class ProcessedPreview:
    source_path: Path
    mode: str
    encoding_used: str
    total_input_rows: int
    output_row_count: int
    empty_rows_removed: int
    duplicate_rows_removed: int
    headers: list[str] = field(default_factory=list)
    preview_rows: list[list[str]] = field(default_factory=list)


@dataclass
class ExportResult:
    operation_id: int
    status: str
    output_path: Path
    rows_written: int
    empty_rows_removed: int
    duplicate_rows_removed: int


def _validate_source_file(path: Path) -> Path:
    if path.is_symlink():
        raise PathSafetyError(f"Symbolic links are not allowed: {path}")
    if not path.exists():
        raise ValidationError(f"Source file does not exist: {path}")
    if not path.is_file():
        raise ValidationError(f"Source path is not a regular file: {path}")
    return path.resolve()


def _detect_encoding(path: Path, preferred: str | None = None) -> str:
    candidates = (preferred,) if preferred else FALLBACK_ENCODINGS
    for enc in candidates:
        try:
            with path.open("r", encoding=enc, newline="") as handle:
                while chunk := handle.read(65536):
                    if "\x00" in chunk:
                        raise ValidationError("File appears to contain binary NUL bytes.")
            return enc
        except UnicodeDecodeError:
            continue
        except LookupError as exc:
            raise ValidationError(f"Unknown encoding '{enc}': {exc}") from exc
        except OSError as exc:
            raise ValidationError(f"Cannot read file '{path.name}': {exc}") from exc
    raise ValidationError(
        f"Unable to decode '{path.name}' with supported encodings ({', '.join(candidates)})."
    )


def _row_digest(parts: list[str]) -> bytes:
    h = hashlib.sha256()
    for part in parts:
        h.update(part.encode("utf-8", errors="surrogateescape"))
        h.update(b"\x1f")
    return h.digest()


class CsvTextProcessor:
    """Memory-conscious CSV and text file inspector, filterer, and exporter."""

    @staticmethod
    def _validate_delimiter(delimiter: str) -> str:
        if len(delimiter) != 1:
            raise ValidationError("CSV delimiter must be a single character.")
        return delimiter

    def inspect_file(
        self,
        source_path: Path,
        *,
        mode: str | None = None,
        delimiter: str = ",",
        encoding: str | None = None,
        sample_limit: int = 50,
    ) -> FileInspection:
        src = _validate_source_file(source_path)
        effective_mode = mode or ("csv" if src.suffix.lower() == ".csv" else "text")
        if effective_mode not in {"csv", "text"}:
            raise ValidationError(f"Unsupported mode: {effective_mode}")
        if effective_mode == "csv":
            self._validate_delimiter(delimiter)

        enc = _detect_encoding(src, preferred=encoding)
        total_rows = 0
        empty_rows = 0
        dup_rows = 0
        col_count = 0
        headers: list[str] = []
        samples: list[list[str]] = []
        seen_digests: set[bytes] = set()

        try:
            with src.open("r", encoding=enc, newline="") as handle:
                if effective_mode == "csv":
                    reader = csv.reader(handle, delimiter=delimiter)
                    for idx, row in enumerate(reader):
                        total_rows += 1
                        if idx == 0:
                            headers = list(row)
                            col_count = len(row)
                        else:
                            col_count = max(col_count, len(row))
                        if not row or all(cell.strip() == "" for cell in row):
                            empty_rows += 1
                        else:
                            digest = _row_digest(row)
                            if idx > 0:
                                if digest in seen_digests:
                                    dup_rows += 1
                                else:
                                    seen_digests.add(digest)
                        if len(samples) < sample_limit:
                            samples.append(row)
                else:
                    col_count = 1
                    headers = ["Line"]
                    for line in handle:
                        text = line.rstrip("\r\n")
                        total_rows += 1
                        if text.strip() == "":
                            empty_rows += 1
                        else:
                            digest = _row_digest([text])
                            if digest in seen_digests:
                                dup_rows += 1
                            else:
                                seen_digests.add(digest)
                        if len(samples) < sample_limit:
                            samples.append([text])
        except csv.Error as exc:
            raise ValidationError(f"Malformed CSV file: {exc}") from exc
        except OSError as exc:
            raise ValidationError(f"Error reading '{src.name}': {exc}") from exc

        return FileInspection(
            source_path=src,
            mode=effective_mode,
            encoding_used=enc,
            total_rows=total_rows,
            column_count=col_count,
            headers=headers,
            empty_row_count=empty_rows,
            duplicate_row_count=dup_rows,
            sample_rows=samples,
        )

    def _iter_processed_rows(
        self,
        src: Path,
        enc: str,
        options: ProcessingOptions,
        stats: dict[str, int],
        *,
        task_ctx: TaskContext | None = None,
    ) -> Iterator[list[str]]:
        if options.mode == "csv":
            delim = self._validate_delimiter(options.delimiter)
            seen: set[bytes] = set()
            col_indices: list[int] | None = None

            with src.open("r", encoding=enc, newline="") as handle:
                reader = csv.reader(handle, delimiter=delim)
                for idx, row in enumerate(reader):
                    if task_ctx is not None and idx % 200 == 0:
                        task_ctx.check_cancelled()
                    stats["input_rows"] += 1

                    if idx == 0:
                        if options.selected_columns:
                            col_indices = []
                            for col_name in options.selected_columns:
                                if col_name not in row:
                                    raise ValidationError(
                                        f"Column '{col_name}' not found in CSV header."
                                    )
                                col_indices.append(row.index(col_name))
                            out_header = [row[i] for i in col_indices]
                        else:
                            out_header = list(row)
                        if options.strip_whitespace:
                            out_header = [c.strip() for c in out_header]
                        stats["output_rows"] += 1
                        yield out_header
                        continue

                    if col_indices is not None:
                        projected = [row[i] if i < len(row) else "" for i in col_indices]
                    else:
                        projected = list(row)

                    if options.strip_whitespace:
                        projected = [c.strip() for c in projected]

                    if options.remove_empty_rows and (
                        not projected or all(c.strip() == "" for c in projected)
                    ):
                        stats["empty_removed"] += 1
                        continue

                    if options.search_query:
                        if options.replace_text is not None:
                            projected = [
                                c.replace(options.search_query, options.replace_text)
                                for c in projected
                            ]
                        else:
                            q = options.search_query.lower()
                            if not any(q in c.lower() for c in projected):
                                continue

                    if options.remove_duplicates:
                        digest = _row_digest(projected)
                        if digest in seen:
                            stats["dup_removed"] += 1
                            continue
                        seen.add(digest)

                    stats["output_rows"] += 1
                    yield projected
        elif options.mode == "text":
            seen = set()
            with src.open("r", encoding=enc, newline="") as handle:
                for idx, raw_line in enumerate(handle):
                    if task_ctx is not None and idx % 200 == 0:
                        task_ctx.check_cancelled()
                    stats["input_rows"] += 1
                    line = raw_line.rstrip("\r\n")
                    if options.strip_whitespace:
                        line = line.strip()
                    if options.remove_empty_rows and line.strip() == "":
                        stats["empty_removed"] += 1
                        continue
                    if options.search_query:
                        if options.replace_text is not None:
                            line = line.replace(options.search_query, options.replace_text)
                        elif options.search_query.lower() not in line.lower():
                            continue
                    if options.remove_duplicates:
                        digest = _row_digest([line])
                        if digest in seen:
                            stats["dup_removed"] += 1
                            continue
                        seen.add(digest)
                    stats["output_rows"] += 1
                    yield [line]
        else:
            raise ValidationError(f"Unsupported processing mode: {options.mode}")

    def preview_processing(
        self,
        source_path: Path,
        options: ProcessingOptions,
        *,
        max_preview_rows: int = 100,
        task_ctx: TaskContext | None = None,
    ) -> ProcessedPreview:
        src = _validate_source_file(source_path)
        enc = _detect_encoding(src, preferred=options.encoding)
        stats = {"input_rows": 0, "output_rows": 0, "empty_removed": 0, "dup_removed": 0}
        preview_rows: list[list[str]] = []
        headers: list[str] = ["Line"] if options.mode == "text" else []

        try:
            for idx, row in enumerate(
                self._iter_processed_rows(src, enc, options, stats, task_ctx=task_ctx)
            ):
                if options.mode == "csv" and idx == 0:
                    headers = row
                    continue
                if len(preview_rows) < max_preview_rows:
                    preview_rows.append(row)
        except csv.Error as exc:
            raise ValidationError(f"Malformed CSV file: {exc}") from exc

        return ProcessedPreview(
            source_path=src,
            mode=options.mode,
            encoding_used=enc,
            total_input_rows=stats["input_rows"],
            output_row_count=stats["output_rows"],
            empty_rows_removed=stats["empty_removed"],
            duplicate_rows_removed=stats["dup_removed"],
            headers=headers,
            preview_rows=preview_rows,
        )

    def export_processed(
        self,
        source_path: Path,
        output_path: Path,
        options: ProcessingOptions,
        history: HistoryManager,
        *,
        allow_rename_on_collision: bool = False,
        task_ctx: TaskContext | None = None,
    ) -> ExportResult:
        src = _validate_source_file(source_path)
        if output_path.is_symlink():
            raise PathSafetyError(f"Output path cannot be a symlink: {output_path}")
        validate_filename(output_path.name)

        resolved_out = output_path.resolve()
        if resolved_out == src:
            raise ValidationError(
                "Cannot overwrite the original input file; choose a different export filename."
            )
        if resolved_out.exists():
            if allow_rename_on_collision:
                resolved_out = resolve_collision_path(resolved_out)
            else:
                raise CollisionError(f"Export destination already exists: {resolved_out.name}")

        enc = _detect_encoding(src, preferred=options.encoding)
        resolved_out.parent.mkdir(parents=True, exist_ok=True)

        op_id = history.start_operation("csv_processor", "export", reversible=False)
        item_id = history.db.add_operation_item(
            op_id,
            str(src),
            str(resolved_out),
            item_status=ItemStatus.PENDING,
        )

        stats = {"input_rows": 0, "output_rows": 0, "empty_removed": 0, "dup_removed": 0}
        fd, tmp_name = tempfile.mkstemp(
            dir=str(resolved_out.parent),
            prefix=".export_",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)

        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as out_handle:
                if options.mode == "csv":
                    delim = self._validate_delimiter(options.delimiter)
                    writer = csv.writer(out_handle, delimiter=delim)
                    for row in self._iter_processed_rows(
                        src, enc, options, stats, task_ctx=task_ctx
                    ):
                        writer.writerow(row)
                else:
                    for row in self._iter_processed_rows(
                        src, enc, options, stats, task_ctx=task_ctx
                    ):
                        out_handle.write(f"{row[0]}\n")
                out_handle.flush()
                os.fsync(out_handle.fileno())

            os.replace(tmp_path, resolved_out)
            history.mark_item_success(item_id, resolved_out)
            history.finish_operation(
                op_id,
                OperationStatus.COMPLETED,
                summary={
                    "source": str(src),
                    "output": str(resolved_out),
                    "rows_written": stats["output_rows"],
                    "empty_removed": stats["empty_removed"],
                    "dup_removed": stats["dup_removed"],
                },
            )
            if task_ctx is not None:
                task_ctx.report_progress(1, 1, "Export complete")

            return ExportResult(
                operation_id=op_id,
                status=OperationStatus.COMPLETED,
                output_path=resolved_out,
                rows_written=stats["output_rows"],
                empty_rows_removed=stats["empty_removed"],
                duplicate_rows_removed=stats["dup_removed"],
            )
        except TaskCancelledError:
            tmp_path.unlink(missing_ok=True)
            history.mark_item_failed(item_id, "Export cancelled by user.")
            history.finish_operation(op_id, OperationStatus.CANCELLED)
            raise
        except (OSError, ValidationError, csv.Error) as exc:
            tmp_path.unlink(missing_ok=True)
            history.mark_item_failed(item_id, str(exc))
            history.finish_operation(op_id, OperationStatus.FAILED, summary={"error": str(exc)})
            raise
