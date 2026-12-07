"""Checked identity values. Pure domain code; no filesystem access."""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import NewType

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_MAX_SEGMENT_BYTES = 255


def _is_uuid4(value: str) -> bool:
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return parsed.version == 4 and parsed.variant == uuid.RFC_4122 and str(parsed) == value


@dataclass(frozen=True, slots=True, order=True)
class NoteId:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _is_uuid4(self.value):
            raise ValueError("note id must be a canonical lowercase UUIDv4")

    @classmethod
    def parse(cls, raw: str) -> NoteId:
        return cls(raw)

    @classmethod
    def from_uuid(cls, value: uuid.UUID) -> NoteId:
        if value.version != 4 or value.variant != uuid.RFC_4122:
            raise ValueError("note id must be UUIDv4")
        return cls(str(value))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, order=True)
class ContentHash:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _HEX64.match(self.value):
            raise ValueError("content hash must be 64 lowercase hex characters")

    @classmethod
    def parse(cls, raw: str) -> ContentHash:
        return cls(raw)

    @classmethod
    def of_bytes(cls, content: bytes) -> ContentHash:
        return cls(hashlib.sha256(content).hexdigest())

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, order=True)
class VaultRelativePath:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise ValueError("path must be text")
        if not self.value or self.value.startswith("/"):
            raise ValueError("path must be nonempty and relative")
        if "\x00" in self.value or "\\" in self.value:
            raise ValueError("path contains a forbidden character")
        try:
            self.value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("path is not valid UTF-8") from exc
        parts = self.value.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise ValueError("path contains an empty, current or parent segment")
        if ".git" in parts:
            raise ValueError(".git is not a content path")
        for part in parts:
            if len(part.encode("utf-8")) > _MAX_SEGMENT_BYTES:
                raise ValueError("path segment is too long")
            if "\n" in part or "\r" in part:
                raise ValueError("path contains a control character")

    @classmethod
    def parse(cls, raw: str) -> VaultRelativePath:
        return cls(raw)

    @property
    def parts(self) -> tuple[str, ...]:
        return tuple(self.value.split("/"))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, order=True)
class VaultFingerprint:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _HEX64.match(self.value):
            raise ValueError("vault fingerprint must be 64 lowercase hex characters")

    @classmethod
    def for_root(cls, root: Path) -> VaultFingerprint:
        material = b"knot-base:local-vault:v1\x00" + os.fsencode(str(root))
        return cls(hashlib.sha256(material).hexdigest())

    def __str__(self) -> str:
        return self.value


SourceId = NewType("SourceId", str)
ChunkId = NewType("ChunkId", str)
ProposalId = NewType("ProposalId", str)
BlobKey = NewType("BlobKey", str)
Revision = NewType("Revision", str)
JobId = NewType("JobId", str)
CacheKey = NewType("CacheKey", str)
# Derived document-structure identity. This namespace is deliberately separate from
# NoteId/SourceId: it is rebuildable index data and is never written into Markdown.
StructuralNodeId = NewType("StructuralNodeId", str)
