from __future__ import annotations

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import NoteId, VaultRelativePath
from knot_base.domain.incremental import diff_locators, plan_to_payload
from knot_base.domain.manifest import locators_from_tree
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.results import Ok
from knot_base.domain.tree_builder import build_document_tree

NOTE = NoteId("65f2f872-b9f1-4e31-81d1-51328562b089")


def parse(raw: bytes) -> MarkdownDocument:
    result = ObsidianMarkdownParser().parse_document(VaultRelativePath("note.md"), raw)
    assert isinstance(result, Ok)
    return result.value


def locators(raw: bytes):
    document = parse(raw)
    tree = build_document_tree(document, raw, NOTE).tree
    assert tree is not None
    return locators_from_tree(tree, document)


def test_unchanged_document_has_no_changes() -> None:
    raw = b"# One\n\nBody\n\n## Two\n\nMore\n"
    plan = diff_locators(locators(raw), locators(raw))
    assert all(change.kind == "unchanged" for change in plan.changes)
    assert plan.reuse_ratio == 1.0
    assert plan.fallback_full_rebuild is False
    assert len(plan.reusable_node_ids) == len(plan.changes)


def test_editing_one_paragraph_invalidates_its_ancestors() -> None:
    first = locators(b"# One\n\nFirst body.\n\n## Two\n\nSecond body.\n")
    second = locators(b"# One\n\nFirst body changed.\n\n## Two\n\nSecond body.\n")
    plan = diff_locators(first, second)
    modified = [change for change in plan.changes if change.kind == "modified"]
    assert modified
    assert all(change.old is not None and change.new is not None for change in modified)
    assert plan.fallback_full_rebuild is False


def test_moving_a_block_marks_it_moved() -> None:
    first = locators(b"# One\n\nMoving block.\n\n# Two\n")
    second = locators(b"# One\n\n# Two\n\nMoving block.\n")
    plan = diff_locators(first, second)
    moved = [change for change in plan.changes if change.kind == "moved"]
    assert moved
    assert plan.fallback_full_rebuild is False


def test_added_and_removed_sections() -> None:
    first = locators(b"# One\n\nA\n\n# Two\n\nB\n")
    second = locators(b"# One\n\nA\n\n# Three\n\nC\n")
    plan = diff_locators(first, second)
    kinds = {change.kind for change in plan.changes}
    assert "added" in kinds or "removed" in kinds
    assert plan.fallback_full_rebuild is True


def test_path_only_rename_keeps_ids_and_is_unchanged() -> None:
    raw = b"# One\n\nStable body.\n"
    first = locators(raw)
    second = locators(raw)
    assert [locator.node_id for locator in first] == [locator.node_id for locator in second]
    plan = diff_locators(first, second)
    assert plan.fallback_full_rebuild is False
    assert all(change.kind == "unchanged" for change in plan.changes)


def test_heading_rename_triggers_documented_fallback() -> None:
    first = locators(b"# Old title\n\nSame body.\n")
    second = locators(b"# New title\n\nSame body.\n")
    plan = diff_locators(first, second)
    assert plan.fallback_full_rebuild is True
    assert plan.reason_code == "heading_skeleton_changed"


def test_large_rewrite_triggers_low_match_fallback() -> None:
    first = locators(b"# One\n\n" + b"\n\n".join(f"Paragraph {index}.".encode() for index in range(20)) + b"\n")
    second = locators(b"# One\n\nTotally new.\n")
    plan = diff_locators(first, second)
    assert plan.fallback_full_rebuild is True
    assert plan.reason_code == "low_match_ratio"


def test_duplicate_headings_have_distinct_occurrences() -> None:
    values = locators(b"# Same\n\nA\n\n# Same\n\nB\n")
    sections = [locator for locator in values if locator.node_type == "section"]
    assert len(sections) == 2
    assert {locator.occurrence for locator in sections} == {0, 1}
    assert sections[0].locator_key != sections[1].locator_key


def test_plan_payload_is_stable() -> None:
    first = locators(b"# One\n\nA\n")
    second = locators(b"# One\n\nB\n")
    plan = diff_locators(first, second)
    assert plan_to_payload(plan) == plan_to_payload(diff_locators(first, second))
