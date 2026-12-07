"""Pinned, budgeted read session for knowledge validation.

The session opens the vault root once, keeps that descriptor for every scan, record read
and excerpt, and re-checks both the path and the descriptor identity before results are
published. It has no write capability and never resolves a source over the network.
"""

from __future__ import annotations

import os
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path

from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.domain.identity import ContentHash, VaultRelativePath
from knot_base.domain.limits import MAX_KNOWLEDGE_READ_BYTES
from knot_base.domain.results import Err, Ok, Result, err
from knot_base.domain.vault import InventoryRules, VaultInventory
from knot_base.runtime.paths import VaultIdentity, identify_vault
from knot_base.runtime.safe_read import hash_regular, open_root, read_regular


@dataclass(slots=True)
class ReadBudget:
    limit: int = MAX_KNOWLEDGE_READ_BYTES
    used: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.limit, int) or isinstance(self.limit, bool) or self.limit <= 0:
            raise ValueError("read budget limit must be positive")

    def reserve(self, size: int) -> bool:
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return False
        if self.used + size > self.limit:
            return False
        self.used += size
        return True


class KnowledgeReadSession:
    """One pinned root for two observations, payload reads and explicit excerpts."""

    def __init__(
        self,
        root: Path,
        *,
        budget: ReadBudget | None = None,
        provider: FileSystemVaultInventoryProvider | None = None,
    ) -> None:
        self._root = root
        self._budget = budget if budget is not None else ReadBudget()
        self._provider = provider if provider is not None else FileSystemVaultInventoryProvider()
        self._effective_root: Path | None = None
        self._root_fd: int | None = None
        self._identity: VaultIdentity | None = None
        self._context: AbstractContextManager[int] | None = None

    def __enter__(self) -> KnowledgeReadSession:
        opened = self.open()
        if isinstance(opened, Err):
            raise RuntimeError(opened.error.code)
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def open(self) -> Result[None]:
        if self._root_fd is not None:
            return Ok(None)
        identity = identify_vault(self._root)
        if isinstance(identity, Err):
            return err(identity.error.code)
        try:
            context = open_root(identity.value.root)
            descriptor = context.__enter__()
        except OSError:
            return err("UNSAFE_PATH")
        self._root_fd = descriptor
        self._effective_root = identity.value.root
        self._identity = identity.value
        # Keep the context manager alive for the session lifetime.
        self._context = context
        return Ok(None)

    def close(self) -> None:
        if self._context is not None:
            self._context.__exit__(None, None, None)
        self._context = None
        self._root_fd = None
        self._identity = None

    @property
    def budget(self) -> ReadBudget:
        return self._budget

    @property
    def root_fd(self) -> int:
        if self._root_fd is None:
            raise RuntimeError("knowledge read session is not open")
        return self._root_fd

    def validate_root(self) -> Result[None]:
        if self._root_fd is None or self._identity is None or self._effective_root is None:
            return err("STALE_REVISION")
        try:
            path_metadata = self._effective_root.stat()
            descriptor_metadata = os.fstat(self._root_fd)
        except OSError:
            return err("STALE_REVISION")
        expected = (self._identity.device, self._identity.inode)
        if (path_metadata.st_dev, path_metadata.st_ino) != expected:
            return err("STALE_REVISION")
        if (descriptor_metadata.st_dev, descriptor_metadata.st_ino) != expected:
            return err("STALE_REVISION")
        return Ok(None)

    def scan(self, rules: InventoryRules, *, hash_paths: frozenset[str] | None = None) -> Result[VaultInventory]:
        if self._root_fd is None:
            return err("STALE_REVISION")
        return self._provider.scan_fd(
            self._root_fd,
            rules,
            hash_paths=hash_paths,
            reserve=self._budget.reserve,
        )

    def read(self, path: VaultRelativePath, limit: int) -> Result[bytes]:
        if self._root_fd is None:
            return err("STALE_REVISION")
        result = read_regular(self._root_fd, path, limit=limit)
        if isinstance(result, Ok) and not self._budget.reserve(len(result.value)):
            return err("INVALID_ARGUMENT")
        return result

    def read_verified(self, path: VaultRelativePath, expected: ContentHash, limit: int) -> Result[bytes]:
        result = self.read(path, limit)
        if isinstance(result, Ok) and ContentHash.of_bytes(result.value) != expected:
            return err("STALE_REVISION")
        return result

    def hash(self, path: VaultRelativePath, limit: int) -> Result[ContentHash]:
        if self._root_fd is None:
            return err("STALE_REVISION")
        try:
            metadata = os.stat(path.value, dir_fd=self._root_fd, follow_symlinks=False)
        except FileNotFoundError:
            return err("NOT_FOUND")
        except OSError:
            return err("IO_FAILURE")
        if not self._budget.reserve(metadata.st_size):
            return err("INVALID_ARGUMENT")
        return hash_regular(self._root_fd, path, limit=limit)


__all__ = ["KnowledgeReadSession", "ReadBudget"]
