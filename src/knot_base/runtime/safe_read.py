"""Guarded, descriptor-relative reads for untrusted paths.

The implementation pins the final target, verifies it is a regular, single-link file on
the same device as the root, and reopens only the pinned descriptor through trusted
Linux procfs. If procfs or pinning is unavailable the read fails closed.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import cast

from knot_base.domain.identity import ContentHash, VaultRelativePath
from knot_base.domain.results import Err, Error, Ok, Result, err

FileCheck = Callable[[os.stat_result], str | None]
AfterPin = Callable[[], None]

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_PIN_FLAGS = os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC
_HASH_CHUNK = 64 * 1024


class GuardedPathError(OSError):
    """Raised by ``open_regular`` when a guarded descriptor cannot be obtained."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@contextmanager
def open_root(root: Path) -> Iterator[int]:
    descriptor = os.open(root, _DIR_FLAGS)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def _close(descriptor: int | None) -> None:
    if descriptor is not None:
        with suppress(OSError):
            os.close(descriptor)


def _read_all(descriptor: int, limit: int) -> bytes:
    chunks: list[bytes] = []
    remaining = limit + 1
    while remaining > 0:
        chunk = os.read(descriptor, min(remaining, 65536))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _pin_regular(
    root_fd: int,
    path: VaultRelativePath,
    file_check: FileCheck | None = None,
) -> Result[tuple[int, os.stat_result]]:
    """Walk to ``path`` and return a pinned descriptor plus its verified metadata."""

    try:
        root_metadata = os.fstat(root_fd)
    except OSError:
        return err("IO_FAILURE")
    if not stat.S_ISDIR(root_metadata.st_mode):
        return err("UNSAFE_PATH")

    descriptor: int | None = None
    pinned: int | None = None
    success = False
    try:
        descriptor = os.dup(root_fd)
        for part in path.parts[:-1]:
            try:
                next_descriptor = os.open(part, _DIR_FLAGS, dir_fd=descriptor)
            except OSError:
                return err("UNSAFE_PATH")
            _close(descriptor)
            descriptor = next_descriptor
            metadata = os.fstat(descriptor)
            if not stat.S_ISDIR(metadata.st_mode):
                return err("UNSAFE_PATH")

        try:
            pinned = os.open(path.parts[-1], _PIN_FLAGS, dir_fd=descriptor)
        except FileNotFoundError:
            return err("NOT_FOUND")
        except OSError:
            return err("UNSAFE_PATH")

        metadata = os.fstat(pinned)
        if not stat.S_ISREG(metadata.st_mode):
            return err("UNSAFE_PATH")
        if metadata.st_nlink != 1:
            return err("UNSAFE_PATH")
        if metadata.st_dev != root_metadata.st_dev:
            return err("UNSAFE_PATH")
        if file_check is not None:
            problem = file_check(metadata)
            if problem is not None:
                return err(problem)
        success = True
        return Ok((pinned, metadata))
    except OSError:
        return err("IO_FAILURE")
    finally:
        _close(descriptor)
        if not success:
            _close(pinned)


def _reopen_verified(pinned: int, metadata: os.stat_result) -> Result[int]:
    """Reopen a pinned descriptor through procfs and verify it still matches."""

    try:
        data = os.open(f"/proc/self/fd/{pinned}", os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return err("UNSAFE_PATH")
    try:
        read_metadata = os.fstat(data)
        if (
            not stat.S_ISREG(read_metadata.st_mode)
            or read_metadata.st_dev != metadata.st_dev
            or read_metadata.st_ino != metadata.st_ino
            or read_metadata.st_nlink != 1
            or read_metadata.st_size != metadata.st_size
            or read_metadata.st_mtime_ns != metadata.st_mtime_ns
        ):
            _close(data)
            return err("UNSAFE_PATH")
    except OSError:
        _close(data)
        return err("IO_FAILURE")
    return Ok(data)


@contextmanager
def open_regular(
    root_fd: int,
    path: VaultRelativePath,
    *,
    file_check: FileCheck | None = None,
    _after_pin: AfterPin | None = None,
) -> Iterator[int]:
    """Yield a verified readable descriptor for a regular file.

    Errors are raised as :class:`GuardedPathError` so callers that prefer ``Result`` can
    use :func:`read_regular` or :func:`hash_regular` instead.
    """

    pinned_result = _pin_regular(root_fd, path, file_check)
    if isinstance(pinned_result, Err):
        raise GuardedPathError(pinned_result.error.code)
    pinned, metadata = pinned_result.value
    data: int | None = None
    try:
        if _after_pin is not None:
            _after_pin()
        reopened = _reopen_verified(pinned, metadata)
        if isinstance(reopened, Err):
            raise GuardedPathError(reopened.error.code)
        data = reopened.value
        yield data
    finally:
        _close(data)
        _close(pinned)


def read_regular(
    root_fd: int,
    path: VaultRelativePath,
    *,
    limit: int,
    file_check: FileCheck | None = None,
    _after_pin: AfterPin | None = None,
) -> Result[bytes]:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        return err("INVALID_ARGUMENT")

    pinned_result = _pin_regular(root_fd, path, file_check)
    if isinstance(pinned_result, Err):
        return pinned_result
    pinned, metadata = pinned_result.value
    data: int | None = None
    try:
        if _after_pin is not None:
            _after_pin()
        reopened = _reopen_verified(pinned, metadata)
        if isinstance(reopened, Err):
            return reopened
        data = reopened.value

        payload = _read_all(data, limit)
        if len(payload) > limit:
            return Err(Error("INVALID_ARGUMENT"))
        after = os.fstat(data)
        if after.st_size != metadata.st_size or after.st_mtime_ns != metadata.st_mtime_ns:
            return err("IO_FAILURE")
        return Ok(payload)
    except OSError:
        return err("IO_FAILURE")
    finally:
        _close(data)
        _close(pinned)


def hash_regular(
    root_fd: int,
    path: VaultRelativePath,
    *,
    limit: int,
    file_check: FileCheck | None = None,
    _after_pin: AfterPin | None = None,
) -> Result[ContentHash]:
    """Stream and hash a regular file without loading it whole."""

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        return err("INVALID_ARGUMENT")

    pinned_result = _pin_regular(root_fd, path, file_check)
    if isinstance(pinned_result, Err):
        return pinned_result
    pinned, metadata = pinned_result.value
    data: int | None = None
    try:
        if _after_pin is not None:
            _after_pin()
        reopened = _reopen_verified(pinned, metadata)
        if isinstance(reopened, Err):
            return reopened
        data = reopened.value

        digest = hashlib.sha256()
        total = 0
        while True:
            chunk = os.read(data, _HASH_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                return err("INVALID_ARGUMENT")
            digest.update(chunk)
        after = os.fstat(data)
        if after.st_size != metadata.st_size or after.st_mtime_ns != metadata.st_mtime_ns or total != metadata.st_size:
            return err("IO_FAILURE")
        return Ok(ContentHash(digest.hexdigest()))
    except OSError:
        return err("IO_FAILURE")
    finally:
        _close(data)
        _close(pinned)


def read_selected_file(path: Path, *, limit: int) -> Result[bytes]:
    """Read an explicitly selected regular file with guarded component checks.

    The caller supplies an absolute path chosen by a human on the command line. Every
    component is opened without following symlinks and the final file must be a regular,
    single-link file whose bytes did not change during the read.
    """

    if not isinstance(path, Path) or not path.is_absolute():
        return err("INVALID_ARGUMENT")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        return err("INVALID_ARGUMENT")

    descriptor: int | None = None
    try:
        descriptor = os.open(path.anchor or "/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        parts = path.parts[1:]
        for index, part in enumerate(parts):
            is_last = index == len(parts) - 1
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
            if not is_last:
                flags |= os.O_DIRECTORY
            try:
                next_descriptor = os.open(part, flags, dir_fd=descriptor)
            except FileNotFoundError:
                return err("NOT_FOUND")
            except OSError:
                return err("UNSAFE_PATH")
            _close(descriptor)
            descriptor = next_descriptor

        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            return err("UNSAFE_PATH")
        payload = _read_all(descriptor, limit)
        if len(payload) > limit:
            return Err(Error("INVALID_ARGUMENT"))
        after = os.fstat(descriptor)
        if after.st_size != metadata.st_size or after.st_mtime_ns != metadata.st_mtime_ns:
            return err("IO_FAILURE")
        return Ok(payload)
    except OSError:
        return err("IO_FAILURE")
    finally:
        _close(descriptor)


def read_optional_config(config_dir: Path, *, limit: int = 65536) -> Result[bytes | None]:
    try:
        metadata = os.lstat(config_dir)
    except FileNotFoundError:
        return Ok(None)
    except OSError:
        return err("IO_FAILURE")
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        return err("UNSAFE_PATH")
    try:
        with open_root(config_dir) as root_fd:
            result = read_regular(
                root_fd,
                VaultRelativePath("config.toml"),
                limit=limit,
                file_check=_config_stat_check,
            )
    except OSError:
        return err("IO_FAILURE")
    if isinstance(result, Err) and result.error.code == "NOT_FOUND":
        return Ok(None)
    return cast("Result[bytes | None]", result)


def _config_stat_check(metadata: os.stat_result) -> str | None:
    if metadata.st_uid != os.getuid():
        return "UNSAFE_PATH"
    if metadata.st_mode & 0o022:
        return "UNSAFE_PATH"
    return None
