"""Unit tests for core/validators.py and core/exceptions.py."""

from __future__ import annotations

from pathlib import Path

import pytest

from automation_suite.core.exceptions import FilenameValidationError, PathSafetyError
from automation_suite.core.validators import (
    resolve_collision_path,
    revalidate_before_mutation,
    validate_directory,
    validate_filename,
    validate_not_self_nested,
    validate_path_within_root,
)


@pytest.mark.parametrize("valid_name", ["report.pdf", "my_file-01.txt", "data (2).csv"])
def test_validate_filename_accepts_safe_names(valid_name: str) -> None:
    assert validate_filename(valid_name) == valid_name


@pytest.mark.parametrize(
    "bad_name",
    ["", ".", "..", "bad<name>.txt", "bad:name.txt", "trailing ", "trailing.", "CON", "nul.txt", "COM1.log"],
)
def test_validate_filename_rejects_unsafe_names(bad_name: str) -> None:
    with pytest.raises(FilenameValidationError):
        validate_filename(bad_name)


def test_validate_path_within_root_and_symlink_rejection(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    inside = root / "file.txt"
    inside.write_text("ok", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("nope", encoding="utf-8")

    assert validate_path_within_root(inside, root) == inside.resolve()

    with pytest.raises(PathSafetyError):
        validate_path_within_root(outside, root)

    symlink = root / "link.txt"
    symlink.symlink_to(inside)
    with pytest.raises(PathSafetyError):
        validate_path_within_root(symlink, root)


def test_validate_directory_and_self_nesting(tmp_path: Path) -> None:
    src = tmp_path / "src_dir"
    src.mkdir()
    sub = src / "nested"
    sub.mkdir()
    other = tmp_path / "backup_dir"
    other.mkdir()

    assert validate_directory(src) == src.resolve()

    with pytest.raises(PathSafetyError):
        validate_not_self_nested(src, sub)

    validate_not_self_nested(src, other)


def test_revalidate_before_mutation_and_collision_resolution(tmp_path: Path) -> None:
    root = tmp_path / "work"
    root.mkdir()
    src = root / "doc.txt"
    src.write_text("hello", encoding="utf-8")
    dst = root / "archive" / "doc.txt"
    dst.parent.mkdir()

    safe_src, safe_dst = revalidate_before_mutation(src, dst, root)
    assert safe_src == src.resolve()
    assert safe_dst == dst

    dst.write_text("existing", encoding="utf-8")
    candidate1 = resolve_collision_path(dst)
    assert candidate1.name == "doc (1).txt"
    candidate1.write_text("existing1", encoding="utf-8")
    candidate2 = resolve_collision_path(dst)
    assert candidate2.name == "doc (2).txt"
