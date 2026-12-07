"""Local content-addressed source store under XDG."""

from __future__ import annotations

import re

from knot_base.adapters.derived_store import DerivedStore
from knot_base.domain.identity import CacheKey, ContentHash, SourceId
from knot_base.domain.limits import MAX_SOURCE_BYTES
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.sources import (
    KNOWN_MEDIA_TYPES,
    MEDIA_SLUGS,
    SOURCE_MANIFEST_SCHEMA_VERSION,
    SourceManifest,
    source_id_for,
    validate_source_bytes,
)
from knot_base.ports import DerivedArtifactReader

_SOURCE_ID = re.compile(r"^src-([0-9a-f]{64})-(md|html|txt|pdf|docx)$")
_MEDIA_BY_SLUG = {slug: media for media, slug in MEDIA_SLUGS.items()}


class LocalSourceStore:
    def __init__(self, store: DerivedStore) -> None:
        self._store = store

    def _blob_key(self, content_hash: ContentHash) -> CacheKey:
        return CacheKey(f"sources/blobs/{content_hash.value}")

    def _meta_key(self, content_hash: ContentHash, media_type: str) -> CacheKey:
        slug = MEDIA_SLUGS[media_type]
        return CacheKey(f"sources/meta/{content_hash.value}-{slug}")

    def stage_local(self, content: bytes, media_type: str) -> Result[SourceRef]:
        if media_type not in KNOWN_MEDIA_TYPES:
            return err("INVALID_ARGUMENT")
        if media_type in {
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }:
            return err("UNAVAILABLE")
        validated = validate_source_bytes(content, media_type)
        if not isinstance(validated, Ok):
            return validated
        content_hash = ContentHash.of_bytes(content)
        source_id = source_id_for(content_hash, media_type)
        blob_key = self._blob_key(content_hash)
        existing = self._store.read_bytes(blob_key, MAX_SOURCE_BYTES)
        if not isinstance(existing, Ok):
            return existing
        if existing.value is not None:
            if existing.value != content:
                return err("IO_FAILURE")
        else:
            written = self._store.write_bytes(blob_key, content)
            if not isinstance(written, Ok):
                return written
        manifest = SourceManifest(
            SOURCE_MANIFEST_SCHEMA_VERSION,
            source_id,
            content_hash,
            media_type,
            len(content),
        )
        meta_key = self._meta_key(content_hash, media_type)
        existing_meta = self._store.read_json(meta_key, 4096)
        if not isinstance(existing_meta, Ok):
            return existing_meta
        expected = {
            "schema_version": manifest.schema_version,
            "source_id": str(manifest.source_id),
            "content_hash": manifest.content_hash.value,
            "media_type": manifest.media_type,
            "size": manifest.size,
        }
        if existing_meta.value != expected:
            written_meta = self._store.write_json(meta_key, expected, max_bytes=4096)
            if not isinstance(written_meta, Ok):
                return written_meta
        return ok(SourceRef(source_id, content_hash, media_type, len(content)))

    def read_by_id(self, source_id: SourceId, limit: int) -> Result[tuple[SourceRef, bytes]]:
        """Read one staged source by its canonical content-addressed id.

        The metadata record is bounded and revalidated against the requested id; the
        blob is read through :meth:`read`, so size, hash and media type are checked again.
        """

        match = _SOURCE_ID.fullmatch(str(source_id))
        if match is None or limit <= 0 or limit > MAX_SOURCE_BYTES:
            return err("INVALID_ARGUMENT")
        content_hash = ContentHash(match.group(1))
        media_type = _MEDIA_BY_SLUG.get(match.group(2))
        if media_type is None:
            return err("INVALID_ARGUMENT")
        metadata = self._store.read_json(self._meta_key(content_hash, media_type), 4096)
        if not isinstance(metadata, Ok):
            return metadata
        if metadata.value is None:
            return err("NOT_FOUND")
        size = metadata.value.get("size")
        if (
            metadata.value.get("schema_version") != SOURCE_MANIFEST_SCHEMA_VERSION
            or metadata.value.get("source_id") != str(source_id)
            or metadata.value.get("content_hash") != content_hash.value
            or metadata.value.get("media_type") != media_type
            or type(size) is not int
            or size < 0
            or size > limit
        ):
            return err("INVALID_ARGUMENT")
        ref = SourceRef(SourceId(str(source_id)), content_hash, media_type, size)
        content = self.read(ref, limit)
        if not isinstance(content, Ok):
            return content
        return ok((ref, content.value))

    def read(self, ref: SourceRef, limit: int) -> Result[bytes]:
        if limit <= 0 or limit > MAX_SOURCE_BYTES:
            return err("INVALID_ARGUMENT")
        if ref.media_type not in KNOWN_MEDIA_TYPES:
            return err("INVALID_ARGUMENT")
        meta_key = self._meta_key(ref.content_hash, ref.media_type)
        metadata = self._store.read_json(meta_key, 4096)
        if not isinstance(metadata, Ok):
            return metadata
        if metadata.value is None:
            return err("NOT_FOUND")
        if (
            metadata.value.get("content_hash") != ref.content_hash.value
            or metadata.value.get("media_type") != ref.media_type
            or metadata.value.get("size") != ref.size
            or metadata.value.get("source_id") != str(ref.id)
        ):
            return err("INVALID_ARGUMENT")
        blob = self._store.read_bytes(self._blob_key(ref.content_hash), limit)
        if not isinstance(blob, Ok):
            return blob
        if blob.value is None:
            return err("NOT_FOUND")
        if len(blob.value) != ref.size or ContentHash.of_bytes(blob.value) != ref.content_hash:
            return err("IO_FAILURE")
        return ok(blob.value)


class LocalSourceReader:
    """Read-only source lookup for preview/show paths that must not create XDG data."""

    def __init__(self, store: DerivedArtifactReader) -> None:
        self._store = store

    def _blob_key(self, content_hash: ContentHash) -> CacheKey:
        return CacheKey(f"sources/blobs/{content_hash.value}")

    def _meta_key(self, content_hash: ContentHash, media_type: str) -> CacheKey:
        slug = MEDIA_SLUGS[media_type]
        return CacheKey(f"sources/meta/{content_hash.value}-{slug}")

    def read_by_id(self, source_id: SourceId, limit: int) -> Result[tuple[SourceRef, bytes]]:
        match = _SOURCE_ID.fullmatch(str(source_id))
        if match is None or limit <= 0 or limit > MAX_SOURCE_BYTES:
            return err("INVALID_ARGUMENT")
        content_hash = ContentHash(match.group(1))
        media_type = _MEDIA_BY_SLUG.get(match.group(2))
        if media_type is None:
            return err("INVALID_ARGUMENT")
        metadata = self._store.read_json(self._meta_key(content_hash, media_type), 4096)
        if not isinstance(metadata, Ok):
            return metadata
        if metadata.value is None:
            return err("NOT_FOUND")
        size = metadata.value.get("size")
        if (
            metadata.value.get("schema_version") != SOURCE_MANIFEST_SCHEMA_VERSION
            or metadata.value.get("source_id") != str(source_id)
            or metadata.value.get("content_hash") != content_hash.value
            or metadata.value.get("media_type") != media_type
            or type(size) is not int
            or size < 0
            or size > limit
        ):
            return err("INVALID_ARGUMENT")
        ref = SourceRef(SourceId(str(source_id)), content_hash, media_type, size)
        blob = self._store.read_bytes(self._blob_key(content_hash), limit)
        if not isinstance(blob, Ok):
            return blob
        if blob.value is None:
            return err("NOT_FOUND")
        if len(blob.value) != size or ContentHash.of_bytes(blob.value) != content_hash:
            return err("IO_FAILURE")
        return ok((ref, blob.value))
