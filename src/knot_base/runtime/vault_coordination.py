"""Pinned vault-root advisory locks and recovery-marker checks."""

from __future__ import annotations

import contextlib
import fcntl
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from knot_base.domain.results import Result, err, ok

RESERVED_SCRATCH = ".kb-txn"
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class LeaseError(OSError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class VaultLease:
    root: Path
    descriptor: int
    device: int
    inode: int
    exclusive: bool


@contextmanager
def open_vault_lease(root: Path, *, mode: str = "exclusive") -> Iterator[VaultLease]:
    if mode not in {"shared", "exclusive"}:
        raise LeaseError("INVALID_ARGUMENT")
    try:
        descriptor = os.open(root, _DIR_FLAGS)
    except OSError as exc:
        raise LeaseError("UNSAFE_PATH") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISDIR(metadata.st_mode):
            raise LeaseError("UNSAFE_PATH")
        operation = fcntl.LOCK_EX if mode == "exclusive" else fcntl.LOCK_SH
        try:
            fcntl.flock(descriptor, operation | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LeaseError("BUSY") from exc
        except OSError as exc:
            raise LeaseError("UNAVAILABLE") from exc
        yield VaultLease(
            root=root,
            descriptor=descriptor,
            device=metadata.st_dev,
            inode=metadata.st_ino,
            exclusive=mode == "exclusive",
        )
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(descriptor)


def check_pending(root_fd: int) -> Result[bool]:
    try:
        metadata = os.stat(RESERVED_SCRATCH, dir_fd=root_fd, follow_symlinks=False)
    except FileNotFoundError:
        return ok(False)
    except OSError:
        return err("IO_FAILURE")
    if stat.S_ISLNK(metadata.st_mode):
        return err("UNSAFE_PATH")
    return ok(True)


__all__ = ["RESERVED_SCRATCH", "LeaseError", "VaultLease", "check_pending", "open_vault_lease"]
