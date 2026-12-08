"""The single allowlisted derived-artifact writer.

The store is bound to an XDG cache directory, never to a vault root, and receives only
validated relative cache keys. Writes are atomic, owner-private and symlink-refusing.
"""

from __future__ import annotations

import contextlib
import fcntl
import itertools
import json
import os
import re
import stat
from collections.abc import Iterator
from pathlib import Path

from knot_base.domain.identity import CacheKey
from knot_base.domain.limits import MAX_CACHE_KEYS, MAX_MANIFEST_JSON_BYTES, MAX_SOURCE_BYTES
from knot_base.domain.results import Err, Ok, Result, err, ok

_KEY = re.compile(r"^[a-z0-9][a-z0-9/_-]{0,255}$")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_COUNTER = itertools.count()


def _validate_key(key: CacheKey) -> tuple[str, ...] | None:
    value = str(key)
    if not _KEY.match(value):
        return None
    parts = tuple(value.split("/"))
    if not 1 <= len(parts) <= 8:
        return None
    if any(part in {"", ".", ".."} for part in parts):
        return None
    return parts


def _close(descriptor: int | None) -> None:
    if descriptor is not None:
        with contextlib.suppress(OSError):
            os.close(descriptor)


class DerivedStore:
    """Atomic JSON/byte store rooted at a validated XDG directory."""

    def __init__(self, store_root: Path) -> None:
        self._root = store_root
        self._ensure_root()

    def _ensure_root(self) -> None:
        try:
            metadata = os.lstat(self._root)
        except FileNotFoundError:
            self._root.mkdir(parents=True, mode=0o700)
            metadata = os.lstat(self._root)
        except OSError as exc:
            raise ValueError("derived store root is unavailable") from exc
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("derived store root must be a real directory")
        if metadata.st_uid != os.getuid():
            raise ValueError("derived store root must be owned by the current user")
        if metadata.st_mode & 0o077:
            self._root.chmod(0o700)

    def _open_root(self) -> int:
        return os.open(self._root, _DIR_FLAGS)

    def _descend(self, root_fd: int, parts: tuple[str, ...], *, create: bool) -> tuple[int | None, str | None]:
        descriptor = os.dup(root_fd)
        try:
            for part in parts:
                try:
                    next_descriptor = os.open(part, _DIR_FLAGS, dir_fd=descriptor)
                except FileNotFoundError:
                    if not create:
                        _close(descriptor)
                        return None, "NOT_FOUND"
                    try:
                        os.mkdir(part, 0o700, dir_fd=descriptor)
                    except FileExistsError:
                        pass
                    except OSError:
                        _close(descriptor)
                        return None, "IO_FAILURE"
                    try:
                        next_descriptor = os.open(part, _DIR_FLAGS, dir_fd=descriptor)
                    except OSError:
                        _close(descriptor)
                        return None, "UNSAFE_PATH"
                except OSError:
                    _close(descriptor)
                    return None, "UNSAFE_PATH"
                _close(descriptor)
                descriptor = next_descriptor
            return descriptor, None
        except OSError:
            _close(descriptor)
            return None, "IO_FAILURE"

    def read_bytes(self, key: CacheKey, limit: int) -> Result[bytes | None]:
        parts = _validate_key(key)
        if parts is None or limit <= 0:
            return err("INVALID_ARGUMENT")
        root_fd = None
        parent_fd = None
        data_fd = None
        try:
            root_fd = self._open_root()
            parent_fd, problem = self._descend(root_fd, parts[:-1], create=False)
            if problem is not None:
                return ok(None) if problem == "NOT_FOUND" else err(problem)
            try:
                data_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
            except FileNotFoundError:
                return ok(None)
            except OSError:
                return err("UNSAFE_PATH")
            metadata = os.fstat(data_fd)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                return err("UNSAFE_PATH")
            chunks: list[bytes] = []
            remaining = limit + 1
            while remaining > 0:
                chunk = os.read(data_fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            payload = b"".join(chunks)
            if len(payload) > limit:
                return err("INVALID_ARGUMENT")
            after = os.fstat(data_fd)
            if after.st_size != metadata.st_size or after.st_mtime_ns != metadata.st_mtime_ns:
                return err("IO_FAILURE")
            return ok(payload)
        except OSError:
            return err("IO_FAILURE")
        finally:
            _close(data_fd)
            _close(parent_fd)
            _close(root_fd)

    def read_json(self, key: CacheKey, limit: int) -> Result[dict[str, object] | None]:
        payload = self.read_bytes(key, limit)
        if not isinstance(payload, Ok):
            return payload
        if payload.value is None:
            return ok(None)
        try:
            decoded = json.loads(payload.value.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return err("IO_FAILURE")
        if not isinstance(decoded, dict):
            return err("IO_FAILURE")
        return ok(decoded)

    def write_bytes(self, key: CacheKey, content: bytes) -> Result[None]:
        parts = _validate_key(key)
        if parts is None or len(content) > MAX_SOURCE_BYTES:
            return err("INVALID_ARGUMENT")
        return self._atomic_write(parts, content, MAX_SOURCE_BYTES)

    def write_json(
        self,
        key: CacheKey,
        payload: dict[str, object],
        *,
        max_bytes: int = MAX_MANIFEST_JSON_BYTES,
    ) -> Result[None]:
        parts = _validate_key(key)
        if parts is None or not isinstance(max_bytes, int) or max_bytes <= 0:
            return err("INVALID_ARGUMENT")
        try:
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError):
            return err("INVALID_ARGUMENT")
        if len(encoded) > max_bytes:
            return err("INVALID_ARGUMENT")
        return self._atomic_write(parts, encoded, max_bytes)

    def publish_immutable_pair(
        self,
        key: CacheKey,
        manifest: bytes,
        payload: bytes,
        *,
        max_manifest_bytes: int,
        max_payload_bytes: int,
    ) -> Result[str]:
        """Publish ``manifest.json`` + ``payload.json`` as one no-replace directory.

        The caller owns the schema. This method only provides a same-filesystem staged
        directory, fsync barriers and the Linux ``renameat2`` no-replace primitive. It
        never falls back to ``os.replace``.
        """

        from knot_base.runtime.transaction_fs import fsync_directory, rename_noreplace

        parts = _validate_key(key)
        if parts is None or not 1 <= len(manifest) <= max_manifest_bytes or not 0 <= len(payload) <= max_payload_bytes:
            return err("INVALID_ARGUMENT")
        root_fd = None
        parent_fd = None
        staging_fd = None
        staging_name = f".staging-{os.getpid()}-{next(_COUNTER)}"
        try:
            root_fd = self._open_root()
            parent_fd, problem = self._descend(root_fd, parts[:-1], create=True)
            if problem is not None:
                return err(problem)
            try:
                os.mkdir(staging_name, 0o700, dir_fd=parent_fd)
            except OSError:
                return err("IO_FAILURE")
            try:
                staging_fd = os.open(staging_name, _DIR_FLAGS, dir_fd=parent_fd)
            except OSError:
                return err("UNSAFE_PATH")
            for name, content in (("manifest.json", manifest), ("payload.json", payload)):
                descriptor = None
                try:
                    descriptor = os.open(
                        name,
                        os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                        0o600,
                        dir_fd=staging_fd,
                    )
                    written = 0
                    while written < len(content):
                        written += os.write(descriptor, content[written:])
                    os.fsync(descriptor)
                except OSError:
                    return err("IO_FAILURE")
                finally:
                    _close(descriptor)
            assert staging_fd is not None
            if isinstance(fsync_directory(staging_fd), Err):
                return err("IO_FAILURE")
            _close(staging_fd)
            staging_fd = None
            assert parent_fd is not None
            renamed = rename_noreplace(parent_fd, staging_name, parent_fd, parts[-1])
            if isinstance(renamed, Err):
                if renamed.error.code == "DESTINATION_CONFLICT":
                    return ok("exists")
                return Err(renamed.error)
            staging_name = ""
            assert parent_fd is not None
            if isinstance(fsync_directory(parent_fd), Err):
                return err("IO_FAILURE")
            return ok("published")
        except OSError:
            return err("IO_FAILURE")
        finally:
            _close(staging_fd)
            if staging_name and parent_fd is not None:
                with contextlib.suppress(OSError):
                    child = os.open(staging_name, _DIR_FLAGS, dir_fd=parent_fd)
                    try:
                        for name in ("manifest.json", "payload.json"):
                            with contextlib.suppress(OSError):
                                os.unlink(name, dir_fd=child)
                    finally:
                        os.close(child)
                    os.rmdir(staging_name, dir_fd=parent_fd)
            _close(parent_fd)
            _close(root_fd)

    def _atomic_write(self, parts: tuple[str, ...], content: bytes, max_bytes: int) -> Result[None]:
        if len(content) > max_bytes:
            return err("INVALID_ARGUMENT")
        root_fd = None
        parent_fd = None
        temp_fd = None
        temp_name = f".tmp-{os.getpid()}-{next(_COUNTER)}"
        try:
            root_fd = self._open_root()
            parent_fd, problem = self._descend(root_fd, parts[:-1], create=True)
            if problem is not None:
                return err(problem)
            try:
                temp_fd = os.open(
                    temp_name,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o600,
                    dir_fd=parent_fd,
                )
            except OSError:
                return err("IO_FAILURE")
            written = 0
            while written < len(content):
                written += os.write(temp_fd, content[written:])
            os.fsync(temp_fd)
            _close(temp_fd)
            temp_fd = None
            try:
                os.replace(temp_name, parts[-1], src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            except OSError:
                return err("IO_FAILURE")
            if parent_fd is not None:
                os.fsync(parent_fd)
            return ok(None)
        except OSError:
            return err("IO_FAILURE")
        finally:
            _close(temp_fd)
            if parent_fd is not None:
                with contextlib.suppress(OSError):
                    os.unlink(temp_name, dir_fd=parent_fd)
            _close(parent_fd)
            _close(root_fd)

    def list_keys(self, prefix: CacheKey) -> Result[tuple[CacheKey, ...]]:
        parts = _validate_key(prefix)
        if parts is None:
            return err("INVALID_ARGUMENT")
        keys: list[CacheKey] = []
        root_fd = None
        try:
            root_fd = self._open_root()
            self._walk_keys(root_fd, parts, (), keys, 0)
        except OSError:
            return err("IO_FAILURE")
        finally:
            _close(root_fd)
        return ok(tuple(sorted(keys)))

    def delete_key(self, key: CacheKey) -> Result[None]:
        parts = _validate_key(key)
        if parts is None:
            return err("INVALID_ARGUMENT")
        root_fd = None
        parent_fd = None
        try:
            root_fd = self._open_root()
            parent_fd, problem = self._descend(root_fd, parts[:-1], create=False)
            if problem is not None:
                return ok(None) if problem == "NOT_FOUND" else err(problem)
            try:
                os.unlink(parts[-1], dir_fd=parent_fd)
            except FileNotFoundError:
                return ok(None)
            except OSError:
                return err("IO_FAILURE")
            return ok(None)
        except OSError:
            return err("IO_FAILURE")
        finally:
            _close(parent_fd)
            _close(root_fd)

    def prune(self, prefix: CacheKey, keep_keys: tuple[CacheKey, ...]) -> Result[tuple[CacheKey, ...]]:
        listed = self.list_keys(prefix)
        if not isinstance(listed, Ok):
            return listed
        keep = {str(key) for key in keep_keys}
        deleted: list[CacheKey] = []
        for key in listed.value:
            if str(key) in keep:
                continue
            removed = self.delete_key(key)
            if not isinstance(removed, Ok):
                return err("IO_FAILURE")
            deleted.append(key)
        return ok(tuple(deleted))

    @contextlib.contextmanager
    def advisory_lock(self, key: CacheKey) -> Iterator[None]:
        """Hold a stable, crash-releasing exclusive ``flock`` on one owner-private inode.

        Unlike :meth:`lock`, the inode is never unlinked while held, so a second process
        opening the same path cannot accidentally acquire a different lock.
        """

        parts = _validate_key(key)
        if parts is None:
            raise ValueError("invalid lock key")
        root_fd = self._open_root()
        parent_fd = None
        lock_fd = None
        try:
            parent_fd, problem = self._descend(root_fd, parts, create=True)
            if problem is not None:
                raise OSError(problem)
            lock_fd = os.open(
                "advisory.lock",
                os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=parent_fd,
            )
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            _close(lock_fd)
            _close(parent_fd)
            _close(root_fd)

    @contextlib.contextmanager
    def lock(self, key: CacheKey) -> Iterator[None]:
        parts = _validate_key(key)
        if parts is None:
            raise ValueError("invalid lock key")
        root_fd = self._open_root()
        parent_fd = None
        lock_fd = None
        lock_name = "lock"
        try:
            parent_fd, problem = self._descend(root_fd, parts, create=True)
            if problem is not None:
                raise OSError(problem)
            lock_fd = os.open(
                lock_name,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=parent_fd,
            )
            try:
                yield
            finally:
                _close(lock_fd)
                lock_fd = None
                with contextlib.suppress(OSError):
                    os.unlink(lock_name, dir_fd=parent_fd)
        finally:
            _close(lock_fd)
            _close(parent_fd)
            _close(root_fd)

    def _walk_keys(
        self,
        descriptor: int,
        parts: tuple[str, ...],
        relative: tuple[str, ...],
        keys: list[CacheKey],
        depth: int,
    ) -> None:
        if depth > 8 or len(keys) >= MAX_CACHE_KEYS:
            return
        try:
            entries = sorted(os.scandir(descriptor), key=lambda item: item.name)
        except OSError:
            return
        for entry in entries:
            if entry.name.startswith(".") or not re.match(r"^[a-z0-9][a-z0-9_-]*$", entry.name):
                continue
            try:
                metadata = os.stat(entry.name, dir_fd=descriptor, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(metadata.st_mode):
                continue
            child = (*relative, entry.name)
            if stat.S_ISDIR(metadata.st_mode):
                try:
                    child_fd = os.open(entry.name, _DIR_FLAGS, dir_fd=descriptor)
                except OSError:
                    continue
                try:
                    self._walk_keys(child_fd, parts, child, keys, depth + 1)
                finally:
                    _close(child_fd)
            elif stat.S_ISREG(metadata.st_mode) and child[: len(parts)] == parts:
                keys.append(CacheKey("/".join(child)))


class DerivedStoreReader:
    """Read-only view over an existing owner-private derived root.

    Lookup never creates, chmods or repairs anything. A missing root is a cache miss;
    a symlinked, foreign-owned or group/world-accessible root fails closed.
    """

    def __init__(self, store_root: Path) -> None:
        self._root = store_root

    def _root_fd(self) -> tuple[int | None, str | None]:
        try:
            metadata = os.lstat(self._root)
        except FileNotFoundError:
            return None, "NOT_FOUND"
        except OSError:
            return None, "IO_FAILURE"
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            return None, "UNSAFE_PATH"
        if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            return None, "UNSAFE_PATH"
        try:
            return os.open(self._root, _DIR_FLAGS), None
        except OSError:
            return None, "UNSAFE_PATH"

    def read_bytes(self, key: CacheKey, limit: int) -> Result[bytes | None]:
        parts = _validate_key(key)
        if parts is None or limit <= 0:
            return err("INVALID_ARGUMENT")
        root_fd, problem = self._root_fd()
        if root_fd is None:
            return ok(None) if problem == "NOT_FOUND" else err(problem or "IO_FAILURE")
        descriptor = None
        data_fd = None
        try:
            descriptor = os.dup(root_fd)
            for part in parts[:-1]:
                try:
                    next_descriptor = os.open(part, _DIR_FLAGS, dir_fd=descriptor)
                except FileNotFoundError:
                    return ok(None)
                except OSError:
                    return err("UNSAFE_PATH")
                _close(descriptor)
                descriptor = next_descriptor
            try:
                data_fd = os.open(
                    parts[-1],
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=descriptor,
                )
            except FileNotFoundError:
                return ok(None)
            except OSError:
                return err("UNSAFE_PATH")
            metadata = os.fstat(data_fd)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                return err("UNSAFE_PATH")
            chunks: list[bytes] = []
            remaining = limit + 1
            while remaining > 0:
                chunk = os.read(data_fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            payload = b"".join(chunks)
            if len(payload) > limit:
                return err("INVALID_ARGUMENT")
            after = os.fstat(data_fd)
            if after.st_size != metadata.st_size or after.st_mtime_ns != metadata.st_mtime_ns:
                return err("IO_FAILURE")
            return ok(payload)
        except OSError:
            return err("IO_FAILURE")
        finally:
            _close(data_fd)
            _close(descriptor)
            _close(root_fd)

    def read_json(self, key: CacheKey, limit: int) -> Result[dict[str, object] | None]:
        payload = self.read_bytes(key, limit)
        if not isinstance(payload, Ok):
            return payload
        if payload.value is None:
            return ok(None)
        try:
            decoded = json.loads(payload.value.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return err("IO_FAILURE")
        if not isinstance(decoded, dict):
            return err("IO_FAILURE")
        return ok(decoded)


def validate_cache_key(key: CacheKey) -> bool:
    return _validate_key(key) is not None
