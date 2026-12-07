"""Source identity, validation and import coverage values."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Literal

from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import CacheKey, ContentHash, SourceId
from knot_base.domain.limits import MAX_SOURCE_BYTES
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Ok, Result, err, ok

SOURCE_MANIFEST_SCHEMA_VERSION = 1
SOURCE_IMPORTER_VERSION = "source-import-v1"
SOURCE_STRUCTURE_SCHEMA_VERSION = 1

SourceMediaType = Literal[
    "text/markdown",
    "text/html",
    "text/plain",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
]
MEDIA_SLUGS: dict[str, str] = {
    "text/markdown": "md",
    "text/html": "html",
    "text/plain": "txt",
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
}
TEXT_MEDIA_TYPES = frozenset({"text/markdown", "text/html", "text/plain"})
KNOWN_MEDIA_TYPES = frozenset(MEDIA_SLUGS)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ELEMENT_NAMES = frozenset(
    {
        "heading",
        "paragraph",
        "list",
        "list_item",
        "table",
        "table_row",
        "table_cell",
        "code",
        "link",
        "image",
        "blockquote",
        "thematic_break",
        "active_content",
        "unsupported",
        "text",
    }
)


@dataclass(frozen=True, slots=True)
class SourceManifest:
    schema_version: int
    source_id: SourceId
    content_hash: ContentHash
    media_type: str
    size: int

    def __post_init__(self) -> None:
        if self.schema_version != SOURCE_MANIFEST_SCHEMA_VERSION:
            raise ValueError("unsupported source manifest schema version")
        if self.media_type not in KNOWN_MEDIA_TYPES:
            raise ValueError("unknown source media type")
        if self.size < 0:
            raise ValueError("source size must be nonnegative")


def source_id_for(content_hash: ContentHash, media_type: str) -> SourceId:
    slug = MEDIA_SLUGS.get(media_type)
    if slug is None:
        raise ValueError("unknown source media type")
    return SourceId(f"src-{content_hash.value}-{slug}")


def _text_is_clean(raw: bytes) -> bool:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    for char in text:
        code = ord(char)
        if code == 0:
            return False
        if code < 0x20 and char not in "\t\n\r":
            return False
    return True


def validate_source_bytes(raw: bytes, media_type: str) -> Result[None]:
    if len(raw) > MAX_SOURCE_BYTES:
        return err("INVALID_ARGUMENT")
    if media_type not in KNOWN_MEDIA_TYPES:
        return err("INVALID_ARGUMENT")
    if media_type in TEXT_MEDIA_TYPES:
        if not _text_is_clean(raw):
            return err("INVALID_ARGUMENT")
        return ok(None)
    if media_type == "application/pdf":
        if not raw.startswith(b"%PDF-"):
            return err("INVALID_ARGUMENT")
        return ok(None)
    if media_type.endswith("wordprocessingml.document"):
        if not raw.startswith(b"PK\x03\x04"):
            return err("INVALID_ARGUMENT")
        return ok(None)
    return err("INVALID_ARGUMENT")


def sniff_media_type(raw: bytes, declared: str | None) -> Result[str]:
    if declared is not None:
        validated = validate_source_bytes(raw, declared)
        if not isinstance(validated, Ok):
            return validated
        return ok(declared)
    if raw.startswith(b"%PDF-"):
        return ok("application/pdf")
    if raw.startswith(b"PK\x03\x04"):
        return ok("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    if _text_is_clean(raw):
        return ok("text/plain")
    return err("INVALID_ARGUMENT")


@dataclass(frozen=True, slots=True)
class ImportMapping:
    input_start: int
    input_end: int
    output_start: int
    output_end: int
    block_ordinal: int | None = None

    def __post_init__(self) -> None:
        if self.input_start < 0 or self.input_end <= self.input_start:
            raise ValueError("input mapping must be a nonempty range")
        if self.output_start < 0 or self.output_end < self.output_start:
            raise ValueError("output mapping must be a valid range")


@dataclass(frozen=True, slots=True)
class ImportCoverage:
    input_bytes: int
    converted_bytes: int
    mapped_input_spans: tuple[tuple[int, int], ...]
    unmapped_input_spans: tuple[tuple[int, int], ...]
    element_counts: tuple[tuple[str, int], ...]
    mappings: tuple[ImportMapping, ...] = ()

    def __post_init__(self) -> None:
        if self.input_bytes < 0 or self.converted_bytes < 0:
            raise ValueError("coverage byte counts must be nonnegative")
        spans = (*self.mapped_input_spans, *self.unmapped_input_spans)
        cursor = 0
        for start, end in sorted(spans):
            if start != cursor or end <= start or end > self.input_bytes:
                raise ValueError("input coverage must partition the source")
            cursor = end
        if cursor != self.input_bytes:
            raise ValueError("input coverage must cover every byte")
        if any(name not in _ELEMENT_NAMES for name, _count in self.element_counts):
            raise ValueError("unknown coverage element name")
        if any(count < 0 for _name, count in self.element_counts):
            raise ValueError("element counts must be nonnegative")


@dataclass(frozen=True, slots=True)
class ImportedSource:
    source_ref: SourceRef
    document: MarkdownDocument
    coverage: ImportCoverage
    diagnostics: tuple[Diagnostic, ...]


@dataclass(frozen=True, slots=True)
class SourceStructureManifest:
    schema_version: int
    source_id: SourceId
    content_hash: ContentHash
    media_type: str
    importer_version: str
    parser_version: str
    block_count: int
    heading_count: int
    coverage: ImportCoverage
    diagnostics: tuple[Diagnostic, ...]
    manifest_digest: str

    def __post_init__(self) -> None:
        if self.schema_version != SOURCE_STRUCTURE_SCHEMA_VERSION:
            raise ValueError("unsupported source structure schema version")
        if self.block_count < 0 or self.heading_count < 0:
            raise ValueError("structure counts must be nonnegative")
        if not _HEX64.match(self.manifest_digest):
            raise ValueError("manifest digest must be 64 lowercase hex characters")


@dataclass(frozen=True, slots=True)
class UnsupportedImport:
    reason_code: str
    detail_code: str


def _coverage_payload(coverage: ImportCoverage) -> dict[str, object]:
    return {
        "input_bytes": coverage.input_bytes,
        "converted_bytes": coverage.converted_bytes,
        "mapped_input_spans": [list(span) for span in coverage.mapped_input_spans],
        "unmapped_input_spans": [list(span) for span in coverage.unmapped_input_spans],
        "element_counts": dict(coverage.element_counts),
        "mappings": [
            {
                "input_start": mapping.input_start,
                "input_end": mapping.input_end,
                "output_start": mapping.output_start,
                "output_end": mapping.output_end,
                "block_ordinal": mapping.block_ordinal,
            }
            for mapping in coverage.mappings
        ],
    }


def build_source_manifest(
    imported: ImportedSource,
    importer_version: str = SOURCE_IMPORTER_VERSION,
) -> SourceStructureManifest:
    payload = {
        "schema_version": SOURCE_STRUCTURE_SCHEMA_VERSION,
        "source_id": str(imported.source_ref.id),
        "content_hash": imported.source_ref.content_hash.value,
        "media_type": imported.source_ref.media_type,
        "importer_version": importer_version,
        "parser_version": imported.document.parser_version,
        "block_count": len(imported.document.blocks),
        "heading_count": len(imported.document.headings),
        "coverage": _coverage_payload(imported.coverage),
        "diagnostics": [diagnostic.to_payload() for diagnostic in imported.diagnostics],
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return SourceStructureManifest(
        SOURCE_STRUCTURE_SCHEMA_VERSION,
        imported.source_ref.id,
        imported.source_ref.content_hash,
        imported.source_ref.media_type,
        importer_version,
        imported.document.parser_version,
        len(imported.document.blocks),
        len(imported.document.headings),
        imported.coverage,
        imported.diagnostics,
        digest,
    )


def source_manifest_key(source_id: SourceId, content_hash: ContentHash) -> CacheKey:
    return CacheKey(f"sources/manifests/{source_id}/{content_hash.value}")
