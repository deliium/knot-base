"""Structural index over the derived XDG store."""

from __future__ import annotations

import hashlib
import json

from knot_base.adapters.derived_store import DerivedStore
from knot_base.domain.identity import CacheKey, ContentHash, NoteId, Revision, VaultFingerprint, VaultRelativePath
from knot_base.domain.indexes import INDEX_SCHEMA_VERSION, IndexFingerprint
from knot_base.domain.limits import MAX_MANIFEST_JSON_BYTES
from knot_base.domain.manifest import tree_from_payload, tree_to_payload
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.structure import AssetHash, DocumentTree

INDEX_VERSION = "structural-v1"
ENVELOPE_SCHEMA_VERSION = 1


def _asset_payload(asset: AssetHash) -> dict[str, str]:
    return {"path": asset.path.value, "content_hash": asset.content_hash.value}


def _fingerprint_payload(fingerprint: IndexFingerprint) -> dict[str, object]:
    return {
        "schema_version": fingerprint.schema_version,
        "index_kind": fingerprint.index_kind,
        "index_version": fingerprint.index_version,
        "parser_version": fingerprint.parser_version,
        "note_id": fingerprint.note_id.value,
        "note_content_hash": fingerprint.note_content_hash.value,
        "asset_hashes": [_asset_payload(asset) for asset in fingerprint.asset_hashes],
        "embedding_model": fingerprint.embedding_model,
        "embedding_model_version": fingerprint.embedding_model_version,
        "embedding_dimensions": fingerprint.embedding_dimensions,
        "embedding_pooling": fingerprint.embedding_pooling,
    }


def revision_for(fingerprint: IndexFingerprint) -> Revision:
    encoded = json.dumps(_fingerprint_payload(fingerprint), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return Revision(hashlib.sha256(encoded).hexdigest())


def fingerprint_from_payload(payload: object) -> IndexFingerprint:
    if not isinstance(payload, dict):
        raise ValueError("malformed fingerprint payload")
    return IndexFingerprint(
        schema_version=int(payload["schema_version"]),
        index_kind=payload["index_kind"],
        index_version=str(payload["index_version"]),
        parser_version=str(payload["parser_version"]),
        note_id=NoteId(str(payload["note_id"])),
        note_content_hash=ContentHash(str(payload["note_content_hash"])),
        asset_hashes=tuple(
            AssetHash(VaultRelativePath(str(item["path"])), ContentHash(str(item["content_hash"])))
            for item in payload.get("asset_hashes", [])
        ),
        embedding_model=payload.get("embedding_model"),
        embedding_model_version=payload.get("embedding_model_version"),
        embedding_dimensions=payload.get("embedding_dimensions"),
        embedding_pooling=payload.get("embedding_pooling"),
    )


class FileStructuralIndex:
    def __init__(self, store: DerivedStore, vault: VaultFingerprint, parser_version: str) -> None:
        if not parser_version.strip():
            raise ValueError("parser version is required")
        self._store = store
        self._vault = vault
        self._parser_version = parser_version

    def _key(self, note_id: NoteId, revision: Revision) -> CacheKey:
        return CacheKey(f"structural/{self._vault.value}/{note_id.value}/{revision}/tree")

    def store(self, tree: DocumentTree, fingerprint: IndexFingerprint) -> Result[None]:
        if fingerprint.note_id != tree.note_id:
            return err("INVALID_ARGUMENT")
        if fingerprint.note_content_hash != tree.raw_hash:
            return err("INVALID_ARGUMENT")
        if fingerprint.index_kind != "structural" or fingerprint.parser_version != tree.parser_version:
            return err("INVALID_ARGUMENT")
        revision = revision_for(fingerprint)
        envelope: dict[str, object] = {
            "schema_version": ENVELOPE_SCHEMA_VERSION,
            "index_version": INDEX_VERSION,
            "fingerprint": _fingerprint_payload(fingerprint),
            "tree": tree_to_payload(tree),
        }
        return self._store.write_json(self._key(tree.note_id, revision), envelope, max_bytes=MAX_MANIFEST_JSON_BYTES)

    def load(self, note_id: NoteId, at: Revision) -> Result[DocumentTree]:
        read = self._store.read_json(self._key(note_id, at), MAX_MANIFEST_JSON_BYTES)
        if not isinstance(read, Ok):
            return read
        if read.value is None:
            return err("NOT_FOUND")
        try:
            if read.value.get("schema_version") != ENVELOPE_SCHEMA_VERSION:
                return err("IO_FAILURE")
            tree = tree_from_payload(read.value.get("tree"))
        except (ValueError, TypeError, KeyError):
            return err("IO_FAILURE")
        if tree.note_id != note_id:
            return err("IO_FAILURE")
        return ok(tree)

    def fingerprint(self, note_id: NoteId, at: Revision) -> Result[IndexFingerprint]:
        read = self._store.read_json(self._key(note_id, at), MAX_MANIFEST_JSON_BYTES)
        if not isinstance(read, Ok):
            return read
        if read.value is None:
            return err("NOT_FOUND")
        try:
            fingerprint = fingerprint_from_payload(read.value.get("fingerprint"))
        except (ValueError, TypeError, KeyError):
            return err("IO_FAILURE")
        if fingerprint.note_id != note_id or fingerprint.index_kind != "structural":
            return err("IO_FAILURE")
        return ok(fingerprint)


def structural_schema_versions() -> tuple[int, int]:
    return INDEX_SCHEMA_VERSION, ENVELOPE_SCHEMA_VERSION
