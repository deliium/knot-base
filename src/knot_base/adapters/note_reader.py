"""Guarded note reader adapter used by structure scans."""

from __future__ import annotations

from pathlib import Path

from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.results import Result
from knot_base.runtime.safe_read import open_root, read_regular


class VaultNoteReader:
    def __init__(self, root: Path) -> None:
        self._root = root

    def read(self, path: VaultRelativePath, limit: int) -> Result[bytes]:
        with open_root(self._root) as root_fd:
            return read_regular(root_fd, path, limit=limit)
