"""Strict, opt-in immutable cache over a dedicated private Git checkout.

Only ``objects/<first-two>/<key>/{manifest.json,payload.json}`` is admitted. Publication
is a no-replace directory rename with fsync barriers; reads are guarded and fail closed.
The cache never receives a vault writer, approval gateway or apply permit.
"""

from __future__ import annotations

import os
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.domain.identity import BlobKey, CacheKey, ContentHash, VaultRelativePath
from knot_base.domain.portable_cache import (
    MAX_CACHE_MANIFEST_BYTES,
    MAX_CACHE_OBJECTS,
    CacheManifestV1,
    PortableCacheInputsV1,
)
from knot_base.domain.records import BlobRef
from knot_base.domain.results import Err, Result, err, ok
from knot_base.runtime.paths import XdgPaths, check_isolated, identify_vault
from knot_base.runtime.safe_read import open_root, read_regular

_MAX_PAYLOAD_BYTES = 16 * 1024


def _object_parts(key: str) -> tuple[VaultRelativePath, VaultRelativePath]:
    return (
        VaultRelativePath(f"objects/{key[:2]}/{key}/manifest.json"),
        VaultRelativePath(f"objects/{key[:2]}/{key}/payload.json"),
    )


class GitCheckoutCacheStore:
    def __init__(self, cache_root: Path, vault_root: Path, paths: XdgPaths) -> None:
        self._root = cache_root
        self._vault = vault_root
        self._paths = paths
        self._store: DerivedStore | None = None

    def validate(self) -> Result[None]:
        from knot_base.runtime.git_state import git_toplevel, probe_git

        if not self._root.is_absolute() or not self._vault.is_absolute():
            return err("INVALID_ARGUMENT")
        identity = identify_vault(self._root)
        if isinstance(identity, Err):
            return identity
        if self._root.name.startswith("."):
            return err("UNSAFE_PATH")
        try:
            resolved_cache = self._root.resolve()
            resolved_vault = self._vault.resolve()
        except OSError:
            return err("IO_FAILURE")
        if resolved_cache == resolved_vault:
            return err("UNSAFE_PATH")
        if resolved_cache.is_relative_to(resolved_vault) or resolved_vault.is_relative_to(resolved_cache):
            return err("UNSAFE_PATH")
        isolated = check_isolated(self._paths, self._root)
        if isinstance(isolated, Err):
            return isolated
        vault_isolated = check_isolated(self._paths, self._vault)
        if isinstance(vault_isolated, Err):
            return vault_isolated
        top = git_toplevel(self._root)
        if isinstance(top, Err):
            return top
        if top.value is None or top.value.resolve() != resolved_cache:
            return err("UNAVAILABLE")
        state = probe_git(self._root)
        if isinstance(state, Err):
            return state
        if not state.value.available or state.value.head is None:
            return err("UNAVAILABLE")
        if state.value.branch != "main":
            return err("UNAVAILABLE")
        return ok(None)

    def _parents_exist(self, path: VaultRelativePath) -> Result[bool]:
        """Distinguish an absent object from an unsafe intermediate path."""

        try:
            with open_root(self._root) as root_fd:
                descriptor = os.dup(root_fd)
                try:
                    for part in path.parts[:-1]:
                        try:
                            following = os.open(
                                part,
                                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=descriptor,
                            )
                        except FileNotFoundError:
                            return ok(False)
                        except OSError:
                            return err("UNSAFE_PATH")
                        os.close(descriptor)
                        descriptor = following
                finally:
                    os.close(descriptor)
        except OSError:
            return err("IO_FAILURE")
        return ok(True)

    def _read(self, path: VaultRelativePath, limit: int) -> Result[bytes | None]:
        present = self._parents_exist(path)
        if isinstance(present, Err):
            return present
        if not present.value:
            return ok(None)
        try:
            with open_root(self._root) as root_fd:
                result = read_regular(root_fd, path, limit=limit)
        except OSError:
            return err("IO_FAILURE")
        if isinstance(result, Err) and result.error.code == "NOT_FOUND":
            return ok(None)
        return result

    def read_manifest(self, key: CacheKey) -> Result[CacheManifestV1 | None]:
        manifest_path, payload_path = _object_parts(str(key))
        raw = self._read(manifest_path, MAX_CACHE_MANIFEST_BYTES)
        if isinstance(raw, Err):
            return raw
        if raw.value is None:
            return ok(None)
        try:
            manifest = CacheManifestV1.decode(raw.value)
        except (ValueError, UnicodeDecodeError):
            return err("IO_FAILURE")
        if manifest.key != str(key):
            return err("IO_FAILURE")
        payload = self._read(payload_path, _MAX_PAYLOAD_BYTES)
        if isinstance(payload, Err):
            return payload
        if payload.value is None:
            return err("IO_FAILURE")
        if len(payload.value) != manifest.payload_size:
            return err("IO_FAILURE")
        if ContentHash.of_bytes(payload.value).value != manifest.payload_sha256:
            return err("IO_FAILURE")
        return ok(manifest)

    def get(self, key: CacheKey) -> Result[BlobRef | None]:
        manifest = self.read_manifest(key)
        if isinstance(manifest, Err):
            return manifest
        if manifest.value is None:
            return ok(None)
        return ok(
            BlobRef(
                BlobKey(str(key)),
                ContentHash(manifest.value.payload_sha256),
                manifest.value.payload_size,
            )
        )

    def get_typed(self, inputs: PortableCacheInputsV1) -> Result[bytes | None]:
        """Return the validated payload only when the full inputs match exactly."""

        key = inputs.key()
        manifest = self.read_manifest(key)
        if isinstance(manifest, Err):
            return manifest
        if manifest.value is None:
            return ok(None)
        if manifest.value.inputs != inputs:
            return err("CACHE_MISMATCH")
        _manifest_path, payload_path = _object_parts(str(key))
        raw = self._read(payload_path, _MAX_PAYLOAD_BYTES)
        if isinstance(raw, Err):
            return raw
        if raw.value is None:
            return err("IO_FAILURE")
        return ok(raw.value)

    def put(self, key: CacheKey, content: bytes) -> Result[BlobRef]:
        """Untyped publication is refused: a manifest must bind full provenance."""

        del key, content
        return err("UNAVAILABLE")

    def put_typed(self, inputs: PortableCacheInputsV1, payload: bytes) -> Result[BlobRef]:
        validated = self.validate()
        if isinstance(validated, Err):
            return validated
        if len(payload) > _MAX_PAYLOAD_BYTES:
            return err("INVALID_ARGUMENT")
        key = inputs.key()
        manifest = CacheManifestV1(
            key=str(key),
            inputs=inputs,
            payload_sha256=ContentHash.of_bytes(payload).value,
            payload_size=len(payload),
        )
        try:
            encoded = manifest.encode()
        except ValueError:
            return err("INVALID_ARGUMENT")
        target = CacheKey(f"objects/{str(key)[:2]}/{key!s}")
        if self._store is None:
            self._store = DerivedStore(self._root)
        published = self._store.publish_immutable_pair(
            target,
            encoded,
            payload,
            max_manifest_bytes=MAX_CACHE_MANIFEST_BYTES,
            max_payload_bytes=_MAX_PAYLOAD_BYTES,
        )
        if isinstance(published, Err):
            return published
        if published.value == "exists":
            existing = self.read_manifest(key)
            if isinstance(existing, Err):
                return existing
            if existing.value is None or existing.value.payload_sha256 != manifest.payload_sha256:
                return err("DESTINATION_CONFLICT")
        return ok(BlobRef(BlobKey(str(key)), ContentHash(manifest.payload_sha256), manifest.payload_size))

    def list_manifests(self) -> Result[tuple[CacheManifestV1, ...]]:
        manifests: list[CacheManifestV1] = []
        try:
            with open_root(self._root) as root_fd:
                try:
                    objects_fd = os.open(
                        "objects", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=root_fd
                    )
                except FileNotFoundError:
                    return ok(())
                except OSError:
                    return err("UNSAFE_PATH")
                try:
                    for prefix in sorted(os.listdir(objects_fd)):  # noqa: PTH208
                        if not (len(prefix) == 2 and all(char in "0123456789abcdef" for char in prefix)):
                            continue
                        prefix_fd = None
                        try:
                            prefix_fd = os.open(
                                prefix,
                                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=objects_fd,
                            )
                        except OSError:
                            continue
                        try:
                            for key_name in sorted(os.listdir(prefix_fd)):  # noqa: PTH208
                                if len(manifests) >= MAX_CACHE_OBJECTS:
                                    return err("INVALID_ARGUMENT")
                                if len(key_name) != 64 or not all(char in "0123456789abcdef" for char in key_name):
                                    continue
                                raw = self._read(
                                    VaultRelativePath(f"objects/{prefix}/{key_name}/manifest.json"),
                                    MAX_CACHE_MANIFEST_BYTES,
                                )
                                if isinstance(raw, Err) or raw.value is None:
                                    continue
                                try:
                                    manifest = CacheManifestV1.decode(raw.value)
                                except (ValueError, UnicodeDecodeError):
                                    continue
                                if manifest.key == key_name:
                                    manifests.append(manifest)
                        finally:
                            if prefix_fd is not None:
                                os.close(prefix_fd)
                finally:
                    os.close(objects_fd)
        except OSError:
            return err("IO_FAILURE")
        return ok(tuple(manifests))

    def status(self) -> Result[dict[str, object]]:
        manifests = self.list_manifests()
        if isinstance(manifests, Err):
            return manifests
        return ok(
            {
                "state": "enabled",
                "objects": len(manifests.value),
                "complete": len(manifests.value) < MAX_CACHE_OBJECTS,
                "artifact": "protected-block-stats-v1",
            }
        )

    def gc_dry_run(self, referenced: frozenset[str]) -> Result[dict[str, object]]:
        manifests = self.list_manifests()
        if isinstance(manifests, Err):
            return manifests
        stored = {item.key for item in manifests.value}
        return ok(
            {
                "dry_run": True,
                "stored": len(stored),
                "referenced": len(referenced),
                "unreferenced": len(stored - referenced),
                "complete": len(stored) < MAX_CACHE_OBJECTS,
                "deleted": 0,
            }
        )


__all__ = ["GitCheckoutCacheStore"]
