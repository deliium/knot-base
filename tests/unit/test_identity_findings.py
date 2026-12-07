from __future__ import annotations

import uuid

from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import ContentHash, VaultRelativePath
from knot_base.domain.identity_report import (
    IdentityDraftSet,
    classify_identities,
    draft_set_to_payload,
    plan_identity_drafts,
)
from knot_base.domain.markdown import Frontmatter
from knot_base.domain.vault import INVENTORY_SCHEMA_VERSION, InventoryEntry, VaultInventory, media_type_for

VALID = "65f2f872-b9f1-4e31-81d1-51328562b089"
OTHER = "cb65b527-e1a0-4717-ad71-0791a24870eb"


class DeterministicFactory:
    def __init__(self, start: int = 1) -> None:
        self._next = start

    def new(self) -> uuid.UUID:
        value = uuid.UUID(int=self._next, version=4)
        self._next += 1
        return value


def frontmatter(raw: bytes) -> Frontmatter:
    return parse_frontmatter(raw).frontmatter


def inventory(paths: list[str]) -> VaultInventory:
    entries = tuple(
        InventoryEntry(
            VaultRelativePath(path),
            "note",
            len(path),
            ContentHash("a" * 64),
            media_type_for(VaultRelativePath(path)),
        )
        for path in sorted(paths)
    )
    return VaultInventory(INVENTORY_SCHEMA_VERSION, entries, (), "b" * 40, False, True)


def classify(raw: bytes, path: str = "note.md") -> VaultInventory:
    return inventory([path])


def finding_for(raw: bytes, path: str = "note.md"):
    report = classify_identities(inventory([path]), ((VaultRelativePath(path), frontmatter(raw)),))
    return report.findings[0]


def test_valid_missing_invalid_and_malformed() -> None:
    valid = finding_for(("---\nid: " + VALID + "\n---\n").encode())
    assert valid.status == "valid" and valid.note_id is not None
    missing = finding_for(b"# no frontmatter\n")
    assert missing.status == "missing"
    invalid = finding_for(("---\nid: " + VALID.upper() + "\n---\n").encode())
    assert invalid.status == "invalid_format"
    malformed = finding_for(b"---\nid: *alias\n---\n")
    assert malformed.status == "malformed_frontmatter"


def test_null_and_sequence_ids_are_malformed() -> None:
    for body in (b"id: null\n", b"id: [a]\n"):
        finding = finding_for(b"---\n" + body + b"---\n")
        assert finding.status == "malformed_frontmatter"


def test_missing_parse_evidence_is_unexamined() -> None:
    report = classify_identities(inventory(["a.md", "b.md"]), ())
    assert {finding.status for finding in report.findings} == {"unexamined"}
    assert report.complete is False


def test_duplicates_have_a_deterministic_keeper() -> None:
    report = classify_identities(
        inventory(["z.md", "a.md"]),
        (
            (VaultRelativePath("z.md"), frontmatter(("---\nid: " + VALID + "\n---\n").encode())),
            (VaultRelativePath("a.md"), frontmatter(("---\nid: " + VALID + "\n---\n").encode())),
        ),
    )
    assert {finding.status for finding in report.findings} == {"duplicate"}
    keeper = [finding for finding in report.findings if finding.keep_existing]
    assert len(keeper) == 1
    assert keeper[0].path == VaultRelativePath("a.md")


def test_drafts_cover_missing_invalid_and_duplicate_losers_but_not_malformed() -> None:
    notes = {
        "valid.md": ("---\nid: " + VALID + "\n---\n").encode(),
        "missing.md": b"# no id\n",
        "invalid.md": b"---\nid: note-alpha\n---\n",
        "malformed.md": b"---\nid: *alias\n---\n",
        "dup-a.md": ("---\nid: " + OTHER + "\n---\n").encode(),
        "dup-b.md": ("---\nid: " + OTHER + "\n---\n").encode(),
    }
    value = inventory(list(notes))
    report = classify_identities(
        value,
        tuple((VaultRelativePath(path), frontmatter(raw)) for path, raw in notes.items()),
    )
    draft_set = plan_identity_drafts(report, value, value.git_head, DeterministicFactory())
    assert isinstance(draft_set, IdentityDraftSet)
    assert draft_set.no_apply is True
    paths = {draft.path.value for draft in draft_set.drafts}
    assert "missing.md" in paths
    assert "invalid.md" in paths
    assert "dup-b.md" in paths
    assert "dup-a.md" not in paths
    assert "malformed.md" not in paths
    assert "valid.md" not in paths


def test_drafts_are_deterministic_and_have_stable_ids() -> None:
    raw = b"---\nid: note-alpha\n---\n"
    value = inventory(["a.md"])
    report = classify_identities(value, ((VaultRelativePath("a.md"), frontmatter(raw)),))
    first = plan_identity_drafts(report, value, value.git_head, DeterministicFactory())
    second = plan_identity_drafts(report, value, value.git_head, DeterministicFactory())
    assert first.drafts[0].draft_id == second.drafts[0].draft_id
    assert first.drafts[0].proposed_note_id == second.drafts[0].proposed_note_id


def test_draft_payload_has_no_apply_and_no_absolute_paths() -> None:
    raw = b"---\nid: note-alpha\n---\n"
    value = inventory(["a.md"])
    report = classify_identities(value, ((VaultRelativePath("a.md"), frontmatter(raw)),))
    draft_set = plan_identity_drafts(report, value, value.git_head, DeterministicFactory())
    payload = draft_set_to_payload(draft_set)
    assert payload["no_apply"] is True
    text = str(payload)
    assert "/home/" not in text
    assert "base_git_head" in payload


def test_draft_id_span_slices_original_value() -> None:
    raw = b"---\nid: note-alpha\n---\n"
    value = inventory(["a.md"])
    report = classify_identities(value, ((VaultRelativePath("a.md"), frontmatter(raw)),))
    draft_set = plan_identity_drafts(report, value, value.git_head, DeterministicFactory())
    span = draft_set.drafts[0].id_span
    assert span is not None
    assert raw[span.start_byte : span.end_byte] == b"note-alpha"


def test_non_note_entries_are_ignored() -> None:
    entries = (
        InventoryEntry(VaultRelativePath("a.md"), "note", 1, ContentHash("a" * 64), "text/markdown"),
        InventoryEntry(VaultRelativePath("b.png"), "attachment", 1, ContentHash("b" * 64), "image/png"),
    )
    inventory_value = VaultInventory(INVENTORY_SCHEMA_VERSION, entries, (), None, None, True)
    report = classify_identities(inventory_value, ())
    assert [finding.path.value for finding in report.findings] == ["a.md"]
