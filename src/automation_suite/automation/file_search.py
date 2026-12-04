"""Module 7: Folder and File Search Utility backend logic (zero Tkinter dependencies)."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from automation_suite.automation.file_organizer import categorize_extension
from automation_suite.core.exceptions import (
    CollisionError,
    PathSafetyError,
    TaskCancelledError,
    ValidationError,
)
from automation_suite.core.validators import (
    resolve_collision_path,
    validate_directory,
    validate_filename,
    validate_path_within_root,
)
from automation_suite.utils.logger import get_logger

if TYPE_CHECKING:
    from automation_suite.core.task_manager import TaskContext

logger = get_logger("automation.file_search")

TEXT_SEARCH_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".txt",
        ".md",
        ".csv",
        ".tsv",
        ".log",
        ".json",
        ".xml",
        ".yaml",
        ".yml",
        ".py",
        ".js",
        ".ts",
        ".html",
        ".css",
        ".ini",
        ".cfg",
        ".conf",
        ".sh",
        ".sql",
    }
)


@dataclass
class SearchCriteria:
    root_dir: Path
    filename_query: str = ""
    case_sensitive: bool = False
    extensions: set[str] | list[str] | tuple[str, ...] = ()
    recursive: bool = True
    min_size: int | None = None
    max_size: int | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None
    content_keyword: str = ""


@dataclass(frozen=True)
class FileSearchMatch:
    name: str
    path: Path
    extension: str
    size: int
    modified_at: datetime
    file_type: str


@dataclass
class FileSearchResult:
    root_dir: Path
    matches: list[FileSearchMatch] = field(default_factory=list)
    scanned_count: int = 0
    skipped: list[tuple[Path, str]] = field(default_factory=list)

    @property
    def total_size_bytes(self) -> int:
        return sum(m.size for m in self.matches)


def _normalize_extensions(extensions: set[str] | list[str] | tuple[str, ...]) -> set[str]:
    result: set[str] = set()
    for raw in extensions:
        ext = raw.strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = f".{ext}"
        result.add(ext)
    return result


def _to_utc_timestamp(dt: datetime) -> float:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).timestamp()
    return dt.astimezone(timezone.utc).timestamp()


def reveal_in_file_manager(target_path: Path) -> None:
    """Safely open the OS file manager highlighting target_path without shell=True."""
    if target_path.is_symlink():
        raise PathSafetyError(f"Cannot reveal symbolic link: {target_path}")
    if not target_path.exists():
        raise ValidationError(f"Path does not exist: {target_path}")
    resolved = target_path.resolve()

    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(resolved)], check=False)
    elif sys.platform == "win32":
        subprocess.run(["explorer", f"/select,{resolved}"], check=False)
    else:
        folder = resolved if resolved.is_dir() else resolved.parent
        subprocess.run(["xdg-open", str(folder)], check=False)


class FileSearcher:
    """Read-only directory searcher with metadata, date/size, and streaming content filters."""

    def search(
        self,
        criteria: SearchCriteria,
        *,
        task_ctx: TaskContext | None = None,
    ) -> FileSearchResult:
        root = validate_directory(criteria.root_dir, must_exist=True)
        if criteria.min_size is not None and criteria.min_size < 0:
            raise ValidationError("Minimum size cannot be negative.")
        if criteria.max_size is not None and criteria.max_size < 0:
            raise ValidationError("Maximum size cannot be negative.")
        if (
            criteria.min_size is not None
            and criteria.max_size is not None
            and criteria.min_size > criteria.max_size
        ):
            raise ValidationError("Minimum size cannot exceed maximum size.")

        ext_filter = _normalize_extensions(criteria.extensions)
        name_query = (
            criteria.filename_query if criteria.case_sensitive else criteria.filename_query.lower()
        )
        content_kw = (
            criteria.content_keyword
            if criteria.case_sensitive
            else criteria.content_keyword.lower()
        )
        after_ts = _to_utc_timestamp(criteria.modified_after) if criteria.modified_after else None
        before_ts = _to_utc_timestamp(criteria.modified_before) if criteria.modified_before else None

        matches: list[FileSearchMatch] = []
        skipped: list[tuple[Path, str]] = []
        visited_dirs: set[Path] = set()
        scanned_count = 0

        def _walk(current: Path) -> None:
            nonlocal scanned_count
            if task_ctx is not None:
                task_ctx.check_cancelled()

            resolved_dir = current.resolve()
            if resolved_dir in visited_dirs:
                return
            visited_dirs.add(resolved_dir)

            try:
                entries = sorted(os.scandir(current), key=lambda e: e.name.lower())
            except OSError as exc:
                skipped.append((current, f"Directory inaccessible: {exc}"))
                return

            for entry in entries:
                if task_ctx is not None:
                    task_ctx.check_cancelled()

                entry_path = Path(entry.path)
                try:
                    if entry.is_symlink():
                        skipped.append((entry_path, "Symbolic link skipped"))
                        continue

                    if entry.is_dir(follow_symlinks=False):
                        if criteria.recursive:
                            _walk(entry_path)
                        continue

                    if not entry.is_file(follow_symlinks=False):
                        continue

                    safe_path = validate_path_within_root(entry_path, root)
                    stat = safe_path.stat(follow_symlinks=False)
                except (PathSafetyError, OSError) as exc:
                    skipped.append((entry_path, str(exc)))
                    continue

                scanned_count += 1
                if task_ctx is not None and scanned_count % 50 == 0:
                    task_ctx.report_progress(0, 0, f"Scanned {scanned_count} file(s)...")

                ext_lower = safe_path.suffix.lower()
                if ext_filter and ext_lower not in ext_filter:
                    continue

                if name_query:
                    target_name = safe_path.name if criteria.case_sensitive else safe_path.name.lower()
                    if name_query not in target_name:
                        continue

                if criteria.min_size is not None and stat.st_size < criteria.min_size:
                    continue
                if criteria.max_size is not None and stat.st_size > criteria.max_size:
                    continue

                if after_ts is not None and stat.st_mtime < after_ts:
                    continue
                if before_ts is not None and stat.st_mtime > before_ts:
                    continue

                if content_kw:
                    if ext_lower not in TEXT_SEARCH_EXTENSIONS:
                        continue
                    if not self._file_contains_keyword(
                        safe_path,
                        content_kw,
                        case_sensitive=criteria.case_sensitive,
                        task_ctx=task_ctx,
                    ):
                        continue

                matches.append(
                    FileSearchMatch(
                        name=safe_path.name,
                        path=safe_path,
                        extension=safe_path.suffix,
                        size=stat.st_size,
                        modified_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
                        file_type=categorize_extension(safe_path.suffix),
                    )
                )

        _walk(root)
        if task_ctx is not None:
            task_ctx.report_progress(1, 1, f"Search complete ({len(matches)} match(es))")

        return FileSearchResult(
            root_dir=root,
            matches=matches,
            scanned_count=scanned_count,
            skipped=skipped,
        )

    @staticmethod
    def _file_contains_keyword(
        path: Path,
        keyword: str,
        *,
        case_sensitive: bool,
        task_ctx: TaskContext | None = None,
    ) -> bool:
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for idx, line in enumerate(handle):
                    if task_ctx is not None and idx % 500 == 0:
                        task_ctx.check_cancelled()
                    haystack = line if case_sensitive else line.lower()
                    if keyword in haystack:
                        return True
        except TaskCancelledError:
            raise
        except OSError:
            return False
        return False

    @staticmethod
    def export_results(
        result: FileSearchResult,
        output_path: Path,
        *,
        fmt: str = "csv",
        allow_rename_on_collision: bool = False,
    ) -> Path:
        if output_path.is_symlink():
            raise PathSafetyError(f"Output path cannot be a symlink: {output_path}")
        validate_filename(output_path.name)

        resolved_out = output_path.resolve()
        if resolved_out.exists():
            if allow_rename_on_collision:
                resolved_out = resolve_collision_path(resolved_out)
            else:
                raise CollisionError(f"Export destination already exists: {resolved_out.name}")

        resolved_out.parent.mkdir(parents=True, exist_ok=True)
        fmt_clean = fmt.lower().strip()

        if fmt_clean == "csv":
            with resolved_out.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(
                    ["name", "path", "extension", "size_bytes", "modified_utc", "file_type"]
                )
                for m in result.matches:
                    writer.writerow(
                        [
                            m.name,
                            str(m.path),
                            m.extension,
                            m.size,
                            m.modified_at.isoformat(),
                            m.file_type,
                        ]
                    )
            return resolved_out

        if fmt_clean == "json":
            payload = {
                "root_dir": str(result.root_dir),
                "scanned_count": result.scanned_count,
                "match_count": len(result.matches),
                "total_size_bytes": result.total_size_bytes,
                "matches": [
                    {
                        "name": m.name,
                        "path": str(m.path),
                        "extension": m.extension,
                        "size_bytes": m.size,
                        "modified_utc": m.modified_at.isoformat(),
                        "file_type": m.file_type,
                    }
                    for m in result.matches
                ],
            }
            resolved_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            return resolved_out

        raise ValidationError(f"Unsupported export format: {fmt}")
