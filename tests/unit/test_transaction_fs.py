from __future__ import annotations

import os
from pathlib import Path

from knot_base.domain.results import Err, Ok
from knot_base.runtime.transaction_fs import (
    fsync_directory,
    read_at,
    rename_noreplace,
    write_noreplace,
)


def test_noreplace_write_and_read(tmp_path: Path) -> None:
    with os.scandir(tmp_path) as _entries:
        pass
    root_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        assert isinstance(write_noreplace(root_fd, "staged", b"payload"), Ok)
        assert isinstance(write_noreplace(root_fd, "staged", b"other"), Err)
        assert isinstance(read_at(root_fd, "staged", limit=64), Ok)
        assert read_at(root_fd, "staged", limit=64).value == b"payload"  # type: ignore[union-attr]
        assert isinstance(fsync_directory(root_fd), Ok)
    finally:
        os.close(root_fd)


def test_rename_noreplace_never_clobbers(tmp_path: Path) -> None:
    root_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        assert isinstance(write_noreplace(root_fd, "source", b"source"), Ok)
        assert isinstance(rename_noreplace(root_fd, "source", root_fd, "target"), Ok)
        assert isinstance(write_noreplace(root_fd, "source", b"again"), Ok)
        conflict = rename_noreplace(root_fd, "source", root_fd, "target")
        assert isinstance(conflict, Err)
        assert read_at(root_fd, "target", limit=64).value == b"source"  # type: ignore[union-attr]
    finally:
        os.close(root_fd)
