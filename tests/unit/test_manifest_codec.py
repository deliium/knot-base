from __future__ import annotations

import json

import pytest

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.manifest import (
    artifact_digest,
    artifact_from_payload,
    artifact_to_payload,
    build_artifact,
    locators_from_tree,
    tree_digest,
)
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.structure import AssetHash
from knot_base.domain.tree_builder import build_document_tree

NOTE = NoteId("65f2f872-b9f1-4e31-81d1-51328562b089")


def artifact(raw: bytes):
    document: MarkdownDocument = ObsidianMarkdownParser().parse_document(VaultRelativePath("note.md"), raw).value  # type: ignore[union-attr]
    tree = build_document_tree(document, raw, NOTE).tree
    assert tree is not None
    return build_artifact(
        VaultRelativePath("note.md"),
        document,
        tree,
        locators_from_tree(tree, document),
        document.diagnostics,
        (AssetHash(VaultRelativePath("assets/a.png"), ContentHash("a" * 64)),),
    )


def test_artifact_round_trips_exactly() -> None:
    value = artifact(b"# One\n\nBody.\n")
    payload = artifact_to_payload(value)
    restored = artifact_from_payload(payload)
    assert artifact_to_payload(restored) == payload
    assert artifact_digest(restored) == artifact_digest(value)


def test_encoding_is_byte_stable() -> None:
    value = artifact(b"# One\n\nBody.\n")
    first = json.dumps(artifact_to_payload(value), sort_keys=True, separators=(",", ":"))
    second = json.dumps(artifact_to_payload(value), sort_keys=True, separators=(",", ":"))
    assert first == second


def test_digest_changes_with_content_and_assets() -> None:
    one = artifact(b"# One\n\nBody.\n")
    two = artifact(b"# One\n\nOther.\n")
    assert artifact_digest(one) != artifact_digest(two)
    assert tree_digest(one.tree) != tree_digest(two.tree)


def test_payload_has_no_absolute_path_timestamp_or_float() -> None:
    value = artifact(b"# One\n\nBody.\n")
    text = json.dumps(artifact_to_payload(value), sort_keys=True)
    assert "/home/" not in text
    assert "note.md" in text
    assert "timestamp" not in text
    assert "e-" not in text


def test_malformed_schema_and_digest_are_rejected() -> None:
    value = artifact(b"# One\n\nBody.\n")
    payload = artifact_to_payload(value)
    payload["manifest"]["schema_version"] = 99  # type: ignore[index]
    with pytest.raises(ValueError):
        artifact_from_payload(payload)

    payload = artifact_to_payload(value)
    payload["manifest"]["tree_digest"] = "f" * 64  # type: ignore[index]
    with pytest.raises(ValueError):
        artifact_from_payload(payload)


def test_duplicate_node_ids_and_invalid_spans_are_rejected() -> None:
    value = artifact(b"# One\n\nBody.\n")
    payload = artifact_to_payload(value)
    nodes = payload["tree"]["nodes"]  # type: ignore[index]
    nodes[1]["node_id"] = nodes[0]["node_id"]  # type: ignore[index]
    with pytest.raises(ValueError):
        artifact_from_payload(payload)

    payload = artifact_to_payload(value)
    payload["tree"]["nodes"][0]["span"] = [0, 0, 1, 1, 0, 0]  # type: ignore[index]
    with pytest.raises(ValueError):
        artifact_from_payload(payload)


def test_unsorted_asset_hashes_are_rejected() -> None:
    value = artifact(b"# One\n\nBody.\n")
    payload = artifact_to_payload(value)
    payload["manifest"]["asset_hashes"] = [  # type: ignore[index]
        {"path": "z.png", "content_hash": "b" * 64},
        {"path": "a.png", "content_hash": "a" * 64},
    ]
    with pytest.raises(ValueError):
        artifact_from_payload(payload)


def test_tree_ids_stay_unchanged_for_identical_bytes() -> None:
    first = artifact(b"# One\n\nBody.\n")
    second = artifact(b"# One\n\nBody.\n")
    assert tree_digest(first.tree) == tree_digest(second.tree)
    assert [node.node_id for node in first.tree.nodes] == [node.node_id for node in second.tree.nodes]
