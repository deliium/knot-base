"""Narrow, descriptor-relative filesystem primitives for the sole writer.

POSIX multi-file rename is not atomic. These helpers provide no-clobber single-step
operations, durable directory syncs and the Linux ``renameat2`` no-replace primitive.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import stat

from knot_base.domain.results import Ok, Result, err, ok

_RENAME_NOREPLACE = 1
_AT_FDCWD = -100
_libc = ctypes.CDLL(None, use_errno=True)
_libc.renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
_libc.renameat2.restype = ctypes.c_int
_COPY_CHUNK = 64 * 1024


def fsync_directory(descriptor: int) -> Result[None]:
    try:
        os.fsync(descriptor)
    except OSError:
        return err("IO_FAILURE")
    return ok(None)


def rename_noreplace(
    source_dir_fd: int,
    source_name: str,
    target_dir_fd: int,
    target_name: str,
) -> Result[None]:
    result = _libc.renameat2(
        source_dir_fd,
        os.fsencode(source_name),
        target_dir_fd,
        os.fsencode(target_name),
        _RENAME_NOREPLACE,
    )
    if result == 0:
        return ok(None)
    problem = ctypes.get_errno()
    if problem == errno.EEXIST:
        return err("DESTINATION_CONFLICT")
    if problem in {errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP}:
        return err("UNAVAILABLE")
    return err("IO_FAILURE")


def write_noreplace(parent_fd: int, name: str, content: bytes, *, mode: int = 0o600) -> Result[None]:
    descriptor: int | None = None
    try:
        descriptor = os.open(
            name,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
            mode,
            dir_fd=parent_fd,
        )
        written = 0
        while written < len(content):
            written += os.write(descriptor, content[written:])
        os.fsync(descriptor)
        return ok(None)
    except FileExistsError:
        return err("DESTINATION_CONFLICT")
    except OSError:
        return err("IO_FAILURE")
    finally:
        if descriptor is not None:
            with contextlib.suppress(OSError):
                os.close(descriptor)


def read_at(parent_fd: int, name: str, *, limit: int) -> Result[bytes]:
    descriptor: int | None = None
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            return err("UNSAFE_PATH")
        if metadata.st_size > limit:
            return err("INVALID_ARGUMENT")
        chunks: list[bytes] = []
        remaining = limit + 1
        while remaining > 0:
            chunk = os.read(descriptor, min(_COPY_CHUNK, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        payload = b"".join(chunks)
        if len(payload) > limit:
            return err("INVALID_ARGUMENT")
        return ok(payload)
    except FileNotFoundError:
        return err("NOT_FOUND")
    except OSError:
        return err("IO_FAILURE")
    finally:
        if descriptor is not None:
            with contextlib.suppress(OSError):
                os.close(descriptor)


def open_subdirectory(parent_fd: int, name: str) -> Result[int]:
    try:
        return ok(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd))
    except FileNotFoundError:
        return err("NOT_FOUND")
    except OSError:
        return err("UNSAFE_PATH")


def ensure_directory(parent_fd: int, name: str, *, mode: int = 0o700) -> Result[bool]:
    try:
        os.mkdir(name, mode, dir_fd=parent_fd)
        return ok(True)
    except FileExistsError:
        child = open_subdirectory(parent_fd, name)
        if isinstance(child, Ok):
            os.close(child.value)
            return ok(False)
        return err("UNSAFE_PATH")
    except OSError:
        return err("IO_FAILURE")


def remove_file(parent_fd: int, name: str) -> Result[None]:
    try:
        os.unlink(name, dir_fd=parent_fd)
        return ok(None)
    except FileNotFoundError:
        return ok(None)
    except OSError:
        return err("IO_FAILURE")


__all__ = [
    "ensure_directory",
    "fsync_directory",
    "open_subdirectory",
    "read_at",
    "remove_file",
    "rename_noreplace",
    "write_noreplace",
]
