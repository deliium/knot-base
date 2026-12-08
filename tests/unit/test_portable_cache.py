from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from knot_base.adapters.portable_cache import GitCheckoutCacheStore
from knot_base.domain.identity import ContentHash
from knot_base.domain.portable_cache import AssetFingerprint, CacheManifestV1, PortableCacheInputsV1
from knot_base.domain.results import Err, Ok
from knot_base.runtime.paths import discover

GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
}


def _inputs(scope: str = "a" * 64) -> PortableCacheInputsV1:
    return PortableCacheInputsV1(
        source_hash="b" * 64,
        assets=(AssetFingerprint("c" * 64, "d" * 64),),
        parser_version="markdown-v1",
        settings=(("dense", "off"), ("graph", "off"), ("include_obsidian", "false"), ("tokenizer", "unicode61")),
        scope_id=scope,
    )


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    environment = {**os.environ, **GIT_ENV}
    for args in (
        ["-c", "init.defaultBranch=main", "init", "-q"],
        ["config", "user.name", "Fixture"],
        ["config", "user.email", "fixture@example.invalid"],
    ):
        subprocess.run(["git", *args], cwd=path, check=True, capture_output=True, env=environment)
    (path / "README").write_text("private cache\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True, env=environment)
    subprocess.run(["git", "commit", "-qm", "seed"], cwd=path, check=True, capture_output=True, env=environment)
    return path


def _paths(tmp_path: Path):
    env = {
        "XDG_CONFIG_HOME": str(tmp_path / "xdg-config"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg-cache"),
        "XDG_DATA_HOME": str(tmp_path / "xdg-data"),
        "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
    }
    result = discover(env, tmp_path / "home")
    assert isinstance(result, Ok)
    return result.value


def test_inputs_key_is_canonical_and_sensitive(tmp_path: Path) -> None:
    first = _inputs()
    second = _inputs()
    assert first.key() == second.key()
    assert first.key() != _inputs(scope="e" * 64).key()
    reordered = PortableCacheInputsV1(
        source_hash=first.source_hash,
        assets=first.assets,
        parser_version=first.parser_version,
        settings=tuple(reversed(first.settings)),
        scope_id=first.scope_id,
    )
    assert reordered.key() == first.key()
    changed = PortableCacheInputsV1(
        source_hash="f" * 64,
        assets=first.assets,
        parser_version=first.parser_version,
        settings=first.settings,
        scope_id=first.scope_id,
    )
    assert changed.key() != first.key()


def test_manifest_round_trip_and_rejects_unknown_fields() -> None:
    inputs = _inputs()
    payload = b'{"counts":{},"schema_version":1}'
    manifest = CacheManifestV1(
        key=str(inputs.key()),
        inputs=inputs,
        payload_sha256=ContentHash.of_bytes(payload).value,
        payload_size=len(payload),
    )
    decoded = CacheManifestV1.decode(manifest.encode())
    assert decoded == manifest
    raw = json.loads(manifest.encode())
    raw["extra"] = True
    with pytest.raises(ValueError):
        CacheManifestV1.decode(json.dumps(raw).encode())


def test_cache_publish_get_and_corruption(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    cache_root = _repo(tmp_path / "cache")
    paths = _paths(tmp_path)
    store = GitCheckoutCacheStore(cache_root, vault, paths)
    assert isinstance(store.validate(), Ok)
    payload = b'{"artifact":"protected-block-stats-v1"}'
    inputs = _inputs()
    published = store.put_typed(inputs, payload)
    assert isinstance(published, Ok), published
    assert store.get(inputs.key()) == published
    assert store.put_typed(inputs, payload) == published
    target = cache_root / "objects" / str(inputs.key())[:2] / str(inputs.key()) / "payload.json"
    target.write_bytes(b"tampered")
    corrupt = store.get(inputs.key())
    assert isinstance(corrupt, Err)
    assert corrupt.error.code == "IO_FAILURE"


def test_cache_rejects_overlap_and_missing_git(tmp_path: Path) -> None:
    cache_root = _repo(tmp_path / "cache")
    paths = _paths(tmp_path)
    nested = GitCheckoutCacheStore(cache_root, cache_root / "vault", paths)
    refused = nested.validate()
    assert isinstance(refused, Err)
    assert refused.error.code == "UNSAFE_PATH"

    plain = tmp_path / "plain"
    plain.mkdir()
    not_git = GitCheckoutCacheStore(plain, tmp_path / "vault", paths)
    refused = not_git.validate()
    assert isinstance(refused, Err)
    assert refused.error.code in {"UNAVAILABLE", "UNSAFE_PATH"}


def test_untyped_put_is_refused_and_typed_hit_is_readable(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    cache_root = _repo(tmp_path / "cache")
    paths = _paths(tmp_path)
    store = GitCheckoutCacheStore(cache_root, vault, paths)
    inputs = _inputs()
    payload = b'{"artifact":"protected-block-stats-v1"}'
    assert isinstance(store.put(inputs.key(), payload), Err)
    assert isinstance(store.get_typed(inputs), Ok)
    assert store.get_typed(inputs) == Ok(None)
    assert isinstance(store.put_typed(inputs, payload), Ok)
    assert store.get_typed(inputs) == Ok(payload)


def test_two_cache_roots_are_independent(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    paths = _paths(tmp_path)
    store_a = GitCheckoutCacheStore(_repo(tmp_path / "cache-a"), vault, paths)
    store_b = GitCheckoutCacheStore(_repo(tmp_path / "cache-b"), vault, paths)
    inputs = _inputs()
    payload = b'{"artifact":"protected-block-stats-v1"}'
    assert isinstance(store_a.put_typed(inputs, payload), Ok)
    assert store_b.get_typed(inputs) == Ok(None)
    assert isinstance(store_b.put_typed(inputs, payload), Ok)
    assert store_b.get_typed(inputs) == Ok(payload)


def test_conflicting_publication_preserves_the_existing_object(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    paths = _paths(tmp_path)
    store = GitCheckoutCacheStore(_repo(tmp_path / "cache"), vault, paths)
    inputs = _inputs()
    assert isinstance(store.put_typed(inputs, b"first"), Ok)
    conflicting = store.put_typed(inputs, b"second")
    assert isinstance(conflicting, Err)
    assert conflicting.error.code == "DESTINATION_CONFLICT"
    assert store.get_typed(inputs) == Ok(b"first")


def test_unsupported_no_replace_publication_is_refused(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    paths = _paths(tmp_path)
    store = GitCheckoutCacheStore(_repo(tmp_path / "cache"), vault, paths)

    class _Unsupported:
        def publish_immutable_pair(self, *args: object, **kwargs: object) -> object:
            from knot_base.domain.results import err

            return err("UNAVAILABLE")

    store._store = _Unsupported()  # type: ignore[assignment]
    refused = store.put_typed(_inputs(), b"payload")
    assert isinstance(refused, Err)
    assert refused.error.code == "UNAVAILABLE"
