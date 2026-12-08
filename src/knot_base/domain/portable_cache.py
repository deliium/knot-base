"""Versioned, canonical inputs and manifests for the optional portable cache.

The cache is a pure function of allowlisted inputs. It never carries canonical notes,
prompts, spans, filenames, path strings, Git HEADs, checkouts or secrets. Keys are derived
from canonical UTF-8 JSON; a matching digest proves integrity, not producer trust.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from knot_base.domain.identity import CacheKey

PORTABLE_CACHE_SCHEMA_VERSION = 1
PORTABLE_CACHE_ARTIFACT = "protected-block-stats-v1"
PORTABLE_CACHE_ALGORITHM = "protected-block-stats-v1"
MAX_CACHE_MANIFEST_BYTES = 16 * 1024
MAX_CACHE_OBJECTS = 10_000
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ALLOWED_SETTINGS = frozenset({"dense", "graph", "include_obsidian", "tokenizer"})
_SETTING_VALUES = frozenset({"off", "local", "true", "false", "heading-leaf-v1", "raw-leaf-v1", "unicode61"})


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _require_hash(value: object, field: str) -> str:
    if not isinstance(value, str) or _HEX64.fullmatch(value) is None:
        raise ValueError(f"{field} must be lowercase sha256")
    return value


@dataclass(frozen=True, slots=True)
class AssetFingerprint:
    path_hash: str
    content_sha256: str

    def __post_init__(self) -> None:
        _require_hash(self.path_hash, "asset path hash")
        _require_hash(self.content_sha256, "asset content hash")

    def as_pair(self) -> list[str]:
        return [self.path_hash, self.content_sha256]


@dataclass(frozen=True, slots=True)
class PortableCacheInputsV1:
    source_hash: str
    assets: tuple[AssetFingerprint, ...]
    parser_version: str
    settings: tuple[tuple[str, str], ...]
    scope_id: str

    def __post_init__(self) -> None:
        _require_hash(self.source_hash, "source hash")
        _require_hash(self.scope_id, "scope id")
        if not self.parser_version.strip():
            raise ValueError("parser version is required")
        ordered_assets = tuple(sorted(self.assets, key=lambda item: (item.path_hash, item.content_sha256)))
        if self.assets != ordered_assets:
            object.__setattr__(self, "assets", ordered_assets)
        if len({item.path_hash for item in self.assets}) != len(self.assets):
            raise ValueError("asset path hashes must be unique")
        ordered_settings = tuple(sorted(self.settings))
        if self.settings != ordered_settings:
            object.__setattr__(self, "settings", ordered_settings)
        if len({key for key, _value in self.settings}) != len(self.settings):
            raise ValueError("settings keys must be unique")
        for key, value in self.settings:
            if key not in _ALLOWED_SETTINGS or value not in _SETTING_VALUES:
                raise ValueError("unsupported portable setting")

    def payload(self) -> dict[str, object]:
        return {
            "schema_version": PORTABLE_CACHE_SCHEMA_VERSION,
            "artifact": PORTABLE_CACHE_ARTIFACT,
            "algorithm": PORTABLE_CACHE_ALGORITHM,
            "source_hash": self.source_hash,
            "assets": [item.as_pair() for item in self.assets],
            "parser_version": self.parser_version,
            "model": None,
            "prompt": None,
            "settings": [[key, value] for key, value in self.settings],
            "scope_id": self.scope_id,
        }

    def key(self) -> CacheKey:
        digest = hashlib.sha256(b"knot-base:portable-cache-inputs:v1\x00" + _canonical(self.payload())).hexdigest()
        return CacheKey(digest)

    @classmethod
    def from_payload(cls, payload: object) -> PortableCacheInputsV1:
        if not isinstance(payload, dict):
            raise ValueError("cache inputs must be an object")
        expected = {
            "schema_version",
            "artifact",
            "algorithm",
            "source_hash",
            "assets",
            "parser_version",
            "model",
            "prompt",
            "settings",
            "scope_id",
        }
        if set(payload) != expected:
            raise ValueError("cache inputs have unknown or missing fields")
        if payload["schema_version"] != PORTABLE_CACHE_SCHEMA_VERSION:
            raise ValueError("unsupported cache inputs schema")
        if payload["artifact"] != PORTABLE_CACHE_ARTIFACT or payload["algorithm"] != PORTABLE_CACHE_ALGORITHM:
            raise ValueError("unsupported cache artifact or algorithm")
        if payload["model"] is not None or payload["prompt"] is not None:
            raise ValueError("the baseline artifact is model-free and prompt-free")
        raw_assets = payload["assets"]
        if not isinstance(raw_assets, list):
            raise ValueError("cache assets must be a list")
        assets: list[AssetFingerprint] = []
        for item in raw_assets:
            if not isinstance(item, list) or len(item) != 2:
                raise ValueError("cache asset must be a pair")
            assets.append(AssetFingerprint(str(item[0]), str(item[1])))
        raw_settings = payload["settings"]
        if not isinstance(raw_settings, list):
            raise ValueError("cache settings must be a list")
        settings: list[tuple[str, str]] = []
        for item in raw_settings:
            if not isinstance(item, list) or len(item) != 2:
                raise ValueError("cache setting must be a pair")
            settings.append((str(item[0]), str(item[1])))
        return cls(
            source_hash=str(payload["source_hash"]),
            assets=tuple(assets),
            parser_version=str(payload["parser_version"]),
            settings=tuple(settings),
            scope_id=str(payload["scope_id"]),
        )


@dataclass(frozen=True, slots=True)
class CacheManifestV1:
    key: str
    inputs: PortableCacheInputsV1
    payload_sha256: str
    payload_size: int

    def __post_init__(self) -> None:
        _require_hash(self.key, "manifest key")
        _require_hash(self.payload_sha256, "payload hash")
        if self.payload_size < 0:
            raise ValueError("payload size must be nonnegative")
        if self.key != str(self.inputs.key()):
            raise ValueError("manifest key does not match its inputs")

    def payload(self) -> dict[str, object]:
        return {
            "schema_version": PORTABLE_CACHE_SCHEMA_VERSION,
            "key": self.key,
            "artifact": PORTABLE_CACHE_ARTIFACT,
            "payload_sha256": self.payload_sha256,
            "payload_size": self.payload_size,
            "inputs": self.inputs.payload(),
        }

    def encode(self) -> bytes:
        encoded = _canonical(self.payload()) + b"\n"
        if len(encoded) > MAX_CACHE_MANIFEST_BYTES:
            raise ValueError("cache manifest is too large")
        return encoded

    @classmethod
    def decode(cls, raw: bytes) -> CacheManifestV1:
        if len(raw) > MAX_CACHE_MANIFEST_BYTES:
            raise ValueError("cache manifest is too large")
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("cache manifest must be an object")
        expected = {"schema_version", "key", "artifact", "payload_sha256", "payload_size", "inputs"}
        if set(payload) != expected:
            raise ValueError("cache manifest has unknown or missing fields")
        if payload["schema_version"] != PORTABLE_CACHE_SCHEMA_VERSION:
            raise ValueError("unsupported cache manifest schema")
        if payload["artifact"] != PORTABLE_CACHE_ARTIFACT:
            raise ValueError("unsupported cache artifact")
        size = payload["payload_size"]
        if type(size) is not int or size < 0 or size > 16 * 1024:
            raise ValueError("invalid cache payload size")
        return cls(
            key=str(payload["key"]),
            inputs=PortableCacheInputsV1.from_payload(payload["inputs"]),
            payload_sha256=str(payload["payload_sha256"]),
            payload_size=size,
        )


__all__ = [
    "MAX_CACHE_MANIFEST_BYTES",
    "MAX_CACHE_OBJECTS",
    "PORTABLE_CACHE_ALGORITHM",
    "PORTABLE_CACHE_ARTIFACT",
    "PORTABLE_CACHE_SCHEMA_VERSION",
    "AssetFingerprint",
    "CacheManifestV1",
    "PortableCacheInputsV1",
]
