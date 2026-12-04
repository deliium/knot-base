from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    SourceId,
    VaultFingerprint,
    VaultRelativePath,
)


def test_note_id_requires_canonical_uuid4() -> None:
    raw = "65f2f872-b9f1-4e31-81d1-51328562b089"
    note = NoteId.parse(raw)
    assert str(note) == raw
    assert NoteId.from_uuid(uuid.UUID(raw)) == note
    with pytest.raises(ValueError):
        NoteId.parse(raw.upper())
    with pytest.raises(ValueError):
        NoteId.parse("not-a-uuid")
    with pytest.raises(ValueError):
        NoteId.parse("65f2f872-b9f1-1e31-81d1-51328562b089")
    with pytest.raises(ValueError):
        NoteId.from_uuid(uuid.uuid1())


def test_identity_is_preserved_across_paths() -> None:
    raw = "cb65b527-e1a0-4717-ad71-0791a24870eb"
    one = VaultRelativePath("Old/Name.md")
    two = VaultRelativePath("New/Name.md")
    note = NoteId.parse(raw)
    assert one != two
    assert NoteId.parse(raw) == note


def test_content_hash_is_strict() -> None:
    digest = ContentHash.of_bytes(b"content")
    assert len(digest.value) == 64
    assert digest.value == "ed7002b439e9ac845f22357d822bac1444730fbdb6016d3ec9432297b9ec9f73"
    with pytest.raises(ValueError):
        ContentHash("ABC")
    with pytest.raises(ValueError):
        ContentHash("0" * 63)


def test_vault_fingerprint_is_deterministic_and_path_scoped() -> None:
    one = VaultFingerprint.for_root(Path("/tmp/vault-one"))
    two = VaultFingerprint.for_root(Path("/tmp/vault-one"))
    other = VaultFingerprint.for_root(Path("/tmp/vault-two"))
    assert one == two
    assert one != other
    assert len(one.value) == 64


def test_source_ids_are_a_separate_runtime_namespace() -> None:
    source = SourceId("source-1")
    assert isinstance(source, str)
    assert source != "65f2f872-b9f1-4e31-81d1-51328562b089"
