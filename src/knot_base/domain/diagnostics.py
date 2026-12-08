"""Shared, bounded diagnostics for inventory, parsing, links and manifests.

Diagnostics are data. They never carry source bytes, decoded document text or absolute
host paths: ``path`` is vault-relative and ``subject_ref`` is a bounded stable identifier
such as a target path, note id or diagnostic subject. The CLI applies a projection
allowlist before anything reaches public output or logs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.limits import MAX_DIAGNOSTICS_PER_RUN, MAX_LINK_TARGET_CHARS
from knot_base.domain.results import Severity
from knot_base.domain.structure import SourceSpan

DiagnosticCode = Literal[
    "symlink_skipped",
    "special_file_skipped",
    "multiply_linked_file",
    "cross_device_file",
    "invalid_utf8_name",
    "case_collision",
    "ignored_directory",
    "note_too_large",
    "asset_too_large_to_hash",
    "hash_failed",
    "unreadable_file",
    "reserved_name_conflict",
    "dirty_worktree",
    "git_unavailable",
    "entry_limit_reached",
    "duplicate_path",
    "unsorted_entries",
    "non_lowercase_extension",
    "frontmatter_missing",
    "frontmatter_unparseable",
    "frontmatter_duplicate_key",
    "frontmatter_unsupported_construct",
    "duplicate_heading",
    "empty_heading_text",
    "duplicate_block_id",
    "unresolved_heading_anchor",
    "unresolved_block_anchor",
    "ambiguous_link",
    "missing_link_target",
    "case_mismatch_link",
    "unsafe_link_target",
    "missing_attachment",
    "orphan_attachment",
    "duplicate_basename",
    "source_link_unresolved_until_v1_03",
    "unclosed_wikilink",
    "empty_link_target",
    "nested_link_ignored",
    "link_target_too_long",
    "malformed_embed",
    "split_inline_ref",
    "transclusion_not_expanded",
    "active_content_dropped",
    "unsupported_media_type",
    "import_coverage_gap",
    "parse_limit_reached",
    "unclosed_fence",
    "unclosed_math",
    "unclosed_html_comment",
    "invalid_utf8_content",
    "empty_document",
    "protected_block_too_large",
    "oversized_paragraph_split",
    "tree_digest_mismatch",
    "duplicate_note_id",
    "missing_note_id",
    "non_uuid_note_id",
    "malformed_note_id",
    "stale_inventory",
    "checkpoint_discarded",
    "cache_corrupt",
    "cache_size_exceeded",
    "orphan_evidence",
    "stale_source_anchor",
    "invalid_evidence",
    "invalid_verification",
    "knowledge_conflict",
    "unsupported_relation_type",
    "invalid_knowledge_timestamp",
    "contradictory_claims",
    "legacy_record_needs_review",
    "invalid_knowledge_record",
    "unsupported_knowledge_schema",
    "knowledge_limit",
]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: DiagnosticCode
    severity: Severity = "warning"
    path: VaultRelativePath | None = None
    span: SourceSpan | None = None
    subject_ref: str | None = None

    def __post_init__(self) -> None:
        if self.severity not in {"info", "warning", "error", "blocking"}:
            raise ValueError("unknown diagnostic severity")
        if self.subject_ref is not None:
            if not isinstance(self.subject_ref, str):
                raise ValueError("subject_ref must be text")
            if len(self.subject_ref) > MAX_LINK_TARGET_CHARS:
                raise ValueError("subject_ref is too long")
            if "\x00" in self.subject_ref or "\n" in self.subject_ref:
                raise ValueError("subject_ref contains a control character")

    def sort_key(self) -> tuple[str, int, str, str]:
        return (
            self.path.value if self.path is not None else "",
            self.span.start_byte if self.span is not None else -1,
            self.code,
            self.subject_ref or "",
        )

    def to_payload(self) -> dict[str, object]:
        span = self.span
        return {
            "code": self.code,
            "severity": self.severity,
            "path": self.path.value if self.path is not None else None,
            "start_byte": span.start_byte if span is not None else None,
            "end_byte": span.end_byte if span is not None else None,
            "start_line": span.start_line if span is not None else None,
            "end_line": span.end_line if span is not None else None,
            "start_column": span.start_column if span is not None else None,
            "end_column": span.end_column if span is not None else None,
            "subject_ref": self.subject_ref,
        }


class DiagnosticBag:
    """Append-only, bounded and deterministically ordered diagnostic collection."""

    def __init__(self, limit: int = MAX_DIAGNOSTICS_PER_RUN) -> None:
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            raise ValueError("diagnostic limit must be positive")
        self._limit = limit
        self._items: list[Diagnostic] = []
        self.dropped = 0

    @property
    def truncated(self) -> bool:
        return self.dropped > 0

    def __len__(self) -> int:
        return len(self._items)

    def add(self, diagnostic: Diagnostic) -> None:
        if len(self._items) >= self._limit:
            self.dropped += 1
            return
        self._items.append(diagnostic)

    def extend(self, diagnostics: tuple[Diagnostic, ...] | list[Diagnostic]) -> None:
        for diagnostic in diagnostics:
            self.add(diagnostic)

    def items(self) -> tuple[Diagnostic, ...]:
        return tuple(sorted(self._items, key=lambda item: item.sort_key()))

    def to_payload(self) -> dict[str, object]:
        return {
            "items": [item.to_payload() for item in self.items()],
            "truncated": self.truncated,
            "dropped": self.dropped,
        }
