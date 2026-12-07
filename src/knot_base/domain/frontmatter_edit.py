"""Pure helpers for locating an existing or absent ``id`` property.

This module never builds replacement bytes. Drafts store the location; the reviewed
ChangeSet in a later milestone performs the edit.
"""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.markdown import Frontmatter
from knot_base.domain.structure import SourceSpan


@dataclass(frozen=True, slots=True)
class IdPropertyLocation:
    key_span: SourceSpan | None
    value_span: SourceSpan | None
    quoted: bool
    insertion_offset: int

    def __post_init__(self) -> None:
        if self.insertion_offset < 0:
            raise ValueError("insertion offset must be nonnegative")
        if (self.key_span is None) != (self.value_span is None):
            raise ValueError("key and value spans must both be present or both absent")


def locate_id_property(frontmatter: Frontmatter) -> IdPropertyLocation | None:
    if frontmatter.status != "parsed":
        return None
    for entry in frontmatter.entries:
        if entry.key != "id":
            continue
        if entry.kind != "scalar" or entry.value_span is None:
            return None
        return IdPropertyLocation(
            key_span=entry.key_span,
            value_span=entry.value_span,
            quoted=entry.quoted,
            insertion_offset=frontmatter.insertion_offset or frontmatter.body_start,
        )
    insertion = frontmatter.insertion_offset
    if insertion is None:
        return None
    return IdPropertyLocation(key_span=None, value_span=None, quoted=False, insertion_offset=insertion)
