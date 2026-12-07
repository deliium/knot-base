"""Derived index descriptors and invalidation contracts.

Every index is rebuildable local data. No index is canonical, no index identifier is
written into a note, and no optional vector database or embedding model is required.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from knot_base.domain.identity import ContentHash, NoteId
from knot_base.domain.structure import AssetHash

IndexKind = Literal["structural", "lexical", "semantic", "graph"]
Pooling = Literal["none", "mean", "cls", "last_token"]

INDEX_SCHEMA_VERSION = 1
INDEX_KINDS = frozenset({"structural", "lexical", "semantic", "graph"})
POOLING_STRATEGIES = frozenset({"none", "mean", "cls", "last_token"})


@dataclass(frozen=True, slots=True)
class IndexFingerprint:
    """Inputs that must match before a derived index entry may be reused.

    Equality is deliberate: a different schema, parser, index implementation, note
    bytes, referenced asset bytes or embedding model invalidates prior derived data.
    """

    schema_version: int
    index_kind: IndexKind
    index_version: str
    parser_version: str
    note_id: NoteId
    note_content_hash: ContentHash
    asset_hashes: tuple[AssetHash, ...] = ()
    embedding_model: str | None = None
    embedding_model_version: str | None = None
    embedding_dimensions: int | None = None
    embedding_pooling: Pooling | None = None

    def __post_init__(self) -> None:
        if self.schema_version != INDEX_SCHEMA_VERSION:
            raise ValueError("unsupported index schema version")
        if self.index_kind not in INDEX_KINDS:
            raise ValueError("unknown index kind")
        if not self.index_version.strip() or not self.parser_version.strip():
            raise ValueError("index and parser versions are required")
        if self.asset_hashes != tuple(sorted(self.asset_hashes)):
            raise ValueError("asset hashes must be sorted")
        paths = [str(asset.path) for asset in self.asset_hashes]
        if len(paths) != len(set(paths)):
            raise ValueError("asset hashes must reference unique paths")
        embedding = (
            self.embedding_model,
            self.embedding_model_version,
            self.embedding_dimensions,
            self.embedding_pooling,
        )
        if self.index_kind == "semantic":
            if any(value is None for value in embedding):
                raise ValueError("semantic indexes require complete embedding model metadata")
            if self.embedding_dimensions is not None and self.embedding_dimensions <= 0:
                raise ValueError("embedding dimensions must be positive")
            if self.embedding_pooling not in POOLING_STRATEGIES:
                raise ValueError("unknown embedding pooling strategy")
            return
        if any(value is not None for value in embedding):
            raise ValueError("only semantic indexes may carry embedding model metadata")

    def is_stale(self, current: IndexFingerprint) -> bool:
        if self.index_kind != current.index_kind:
            raise ValueError("cannot compare fingerprints from different index kinds")
        return self != current
