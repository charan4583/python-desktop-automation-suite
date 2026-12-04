"""Phase 7 QA & Stress Tests: large files, 500-file batches, Unicode, disappearing files, and multi-crash recovery."""

from __future__ import annotations

import queue
import shutil
import time
from pathlib import Path

from automation_suite.app import AutomationApp
from automation_suite.automation.backup_manager import BackupManager
from automation_suite.automation.batch_renamer import BatchRenamer, RenameRule
from automation_suite.automation.bulk_extension_renamer import BulkExtensionRenamer
from automation_suite.automation.csv_text_processor import CsvTextProcessor, ProcessingOptions
from automation_suite.automation.duplicate_finder import DuplicateFinder
from automation_suite.automation.file_organizer import FileOrganizer
from automation_suite.automation.file_search import FileSearcher, SearchCriteria
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import OperationStatus


def test_large_file_last_byte_difference_in_duplicate_finder(tmp_path: Path) -> None:
    root = tmp_path / "large_dups"
    root.mkdir()
    base = b"A" * (2 * 1024 * 1024)  # 2 MB (>32x 64KB chunks)
    (root / "copy1.bin").write_bytes(base + b"0")
    (root / "copy2.bin").write_bytes(base + b"0")
    (root / "diff_tail.bin").write_bytes(base + b"1")

    finder = DuplicateFinder()
    res = finder.scan(root)
    assert len(res.groups) == 1
    assert {f.path.name for f in res.groups[0].files} == {"copy1.bin", "copy2.bin"}


def test_500_file_organize_execute_and_rollback(tmp_path: Path) -> None:
    work = tmp_path / "bulk_500"
    work.mkdir()
    for i in range(500):
        ext = ".txt" if i % 2 == 0 else ".py"
        (work / f"item_{i:03d}{ext}").write_text(f"v{i}", encoding="utf-8")

    app = AutomationApp(data_dir=tmp_path / "appdata")
    try:
        org = FileOrganizer()
        prev = org.preview(work)
        assert len(prev.items) == 500
        res = org.execute(prev, app.history)
        assert res.status == OperationStatus.COMPLETED
        assert res.moved_count == 500

        rb = app.history.rollback_operation(res.operation_id)
        assert rb["status"] == OperationStatus.ROLLED_BACK
        assert rb["reverted"] == 500
        assert (work / "item_000.txt").exists()
        assert (work / "item_499.py").exists()
    finally:
        app.shutdown()


def test_unicode_and_special_character_filenames_across_modules(tmp_path: Path) -> None:
    work = tmp_path / "unicode_work"
    work.mkdir()
    u_txt = work / "résumé (final) — 2026.txt"
    u_csv = work / "données [utf8].csv"
    u_txt.write_text("bonjour café", encoding="utf-8")
    u_csv.write_text("col\ncafé\ncafé\n", encoding="utf-8")

    app = AutomationApp(data_dir=tmp_path / "appdata")
    try:
        # BatchRenamer
        ren = BatchRenamer()
        r_prev = ren.preview([u_txt], RenameRule(prefix="ok_"))
        r_res = ren.execute(r_prev, app.history)
        assert r_res.renamed_count == 1
        renamed_txt = work / "ok_résumé (final) — 2026.txt"
        assert renamed_txt.exists()

        # BulkExtensionRenamer
        ext_ren = BulkExtensionRenamer()
        e_prev = ext_ren.preview([renamed_txt], ".md", root_dir=work)
        e_res = ext_ren.execute(e_prev, app.history)
        assert e_res.renamed_count == 1
        md_file = work / "ok_résumé (final) — 2026.md"
        assert md_file.exists()

        # CsvTextProcessor
        csv_proc = CsvTextProcessor()
        out_csv = work / "données_clean.csv"
        c_res = csv_proc.export_processed(
            u_csv,
            out_csv,
            ProcessingOptions(mode="csv", remove_duplicates=True),
            app.history,
        )
        assert c_res.rows_written == 2

        # FileSearcher
        searcher = FileSearcher()
        s_res = searcher.search(SearchCriteria(root_dir=work, filename_query="résumé"))
        assert [m.name for m in s_res.matches] == [md_file.name]
    finally:
        app.shutdown()


def test_disappearing_file_between_preview_and_execute(tmp_path: Path) -> None:
    work = tmp_path / "disappear"
    work.mkdir()
    f1 = work / "keep.txt"
    f2 = work / "vanish.txt"
    f1.write_text("stay", encoding="utf-8")
    f2.write_text("gone", encoding="utf-8")

    app = AutomationApp(data_dir=tmp_path / "appdata")
    try:
        org = FileOrganizer()
        prev = org.preview(work)
        f2.unlink()  # Disappears before execution

        res = org.execute(prev, app.history)
        assert res.status == OperationStatus.PARTIAL
        assert res.moved_count == 1
        assert res.failed_count == 1
        assert (work / "Documents" / "keep.txt").exists()
    finally:
        app.shutdown()


def test_multi_operation_crash_recovery_on_restart(tmp_path: Path) -> None:
    data_dir = tmp_path / "multi_crash_data"
    app = AutomationApp(data_dir=data_dir)
    try:
        # 1. Interrupted move
        op_move = app.history.start_operation("file_organizer", "organize", reversible=True)
        m_src = tmp_path / "m.txt"
        m_src.write_text("move", encoding="utf-8")
        app.history.record_pending_item(op_move, m_src, tmp_path / "Docs" / "m.txt")

        # 2. Interrupted delete
        op_del = app.history.start_operation("duplicate_finder", "delete", reversible=False)
        d_src = tmp_path / "d.txt"
        d_src.write_text("del", encoding="utf-8")
        app.history.record_pending_item(op_del, d_src, d_src)

        # 3. Interrupted backup copy
        op_bak = app.history.start_operation("backup_restore", "backup", reversible=False)
        b_src = tmp_path / "b.txt"
        b_src.write_text("bak", encoding="utf-8")
        b_dst = tmp_path / "bak" / "b.txt"
        b_dst.parent.mkdir()
        app.history.record_pending_item(op_bak, b_src, b_dst)
        shutil.copy2(str(b_src), str(b_dst))

        # 4. Interrupted rollback
        op_rb = app.history.start_operation("batch_renamer", "rename", reversible=True)
        r_src = tmp_path / "r_orig.txt"
        r_src.write_text("rb", encoding="utf-8")
        r_dst = tmp_path / "r_new.txt"
        i_rb = app.history.record_pending_item(op_rb, r_src, r_dst)
        shutil.move(str(r_src), str(r_dst))
        app.history.mark_item_success(i_rb, r_dst)
        app.database.update_operation_status(op_rb, OperationStatus.ROLLING_BACK, ended=False)
        shutil.move(str(r_dst), str(r_src))
    finally:
        app.shutdown()

    restarted = AutomationApp(data_dir=data_dir)
    try:
        assert len(restarted.startup_reconciliation) == 4
        assert d_src.exists()  # Never auto-deleted
        assert restarted.database.get_operation(op_rb)["status"] == OperationStatus.ROLLED_BACK
    finally:
        restarted.shutdown()


def test_concurrent_task_manager_mixed_completion_and_cancellation(tmp_path: Path) -> None:
    app = AutomationApp(data_dir=tmp_path / "conc_qa")
    try:
        def fast_job(ctx: TaskContext) -> str:
            ctx.report_progress(1, 1, "done")
            return "ok"

        def slow_job(ctx: TaskContext) -> None:
            for _ in range(100):
                ctx.check_cancelled()
                time.sleep(0.01)

        t1 = app.task_manager.submit("fast1", fast_job)
        t2 = app.task_manager.submit("slow1", slow_job)
        t3 = app.task_manager.submit("fast2", fast_job)
        t4 = app.task_manager.submit("slow2", slow_job)

        time.sleep(0.03)
        app.task_manager.cancel(t2)
        app.task_manager.cancel(t4)

        for tid in (t1, t2, t3, t4):
            app.task_manager.wait_for(tid, timeout=3.0)

        events = app.task_manager.drain_events()
        terminal = {e.task_id: e.event_type for e in events if e.event_type in {"completed", "cancelled", "failed"}}
        assert terminal == {t1: "completed", t2: "cancelled", t3: "completed", t4: "cancelled"}
        assert app.task_manager.active_task_ids() == []
    finally:
        app.shutdown()
