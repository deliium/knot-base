"""Source staging and inert import orchestration."""

from __future__ import annotations

from knot_base.domain.records import SourceRef
from knot_base.domain.results import Ok, Result, ok
from knot_base.domain.sources import ImportedSource, SourceManifest
from knot_base.ports import SourceImporter, SourceStore


def stage_source(store: SourceStore, content: bytes, media_type: str) -> Result[SourceRef]:
    return store.stage_local(content, media_type)


def source_manifest_to_public(manifest: SourceManifest) -> dict[str, object]:
    return {
        "schema_version": manifest.schema_version,
        "source_id": str(manifest.source_id),
        "content_hash": manifest.content_hash.value,
        "media_type": manifest.media_type,
        "size": manifest.size,
    }


def import_source(importer: SourceImporter, ref: SourceRef, raw: bytes) -> Result[ImportedSource]:
    result = importer.import_source(ref, raw)
    if not isinstance(result, Ok):
        return result
    return ok(result.value)
