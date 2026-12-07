"""Locator-based incremental matching and invalidation policy.

Derived node ids are stable-*as-possible*, not identity. Matching describes semantic
correspondence; only an exact id plus equal content hash is reusable by id.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from knot_base.domain.manifest import NodeLocator

NodeChangeKind = Literal["unchanged", "added", "removed", "modified", "moved"]


@dataclass(frozen=True, slots=True)
class NodeChange:
    kind: NodeChangeKind
    old: NodeLocator | None
    new: NodeLocator | None


@dataclass(frozen=True, slots=True)
class IncrementalPlan:
    previous_digest: str
    next_digest: str
    changes: tuple[NodeChange, ...]
    invalidated_node_ids: tuple[str, ...]
    reusable_node_ids: tuple[str, ...]
    reuse_ratio: float
    fallback_full_rebuild: bool
    reason_code: str


def _heading_skeleton(locators: tuple[NodeLocator, ...]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple(
        (locator.node_type, locator.heading_path)
        for locator in sorted(locators, key=lambda item: (item.span.start_byte, item.ordinal))
        if locator.node_type == "section"
    )


def diff_locators(previous: tuple[NodeLocator, ...], next_locators: tuple[NodeLocator, ...]) -> IncrementalPlan:
    old_remaining = list(enumerate(previous))
    changes: list[NodeChange] = []
    reusable: list[str] = []
    invalidated: set[str] = set()
    matched_old: set[int] = set()

    new_by_id = {locator.node_id: index for index, locator in enumerate(next_locators)}
    used_new: set[int] = set()

    # 1. exact node id
    for old_index, old in old_remaining:
        new_index = new_by_id.get(old.node_id)
        if new_index is None or new_index in used_new:
            continue
        new = next_locators[new_index]
        if old.content_hash == new.content_hash:
            changes.append(NodeChange("unchanged", old, new))
            reusable.append(str(old.node_id))
        else:
            changes.append(NodeChange("modified", old, new))
            invalidated.add(str(old.node_id))
        used_new.add(new_index)
        matched_old.add(old_index)

    # 2/3. same locator key, equal or different content
    new_by_key: dict[object, list[int]] = {}
    for index, locator in enumerate(next_locators):
        if index in used_new:
            continue
        new_by_key.setdefault(locator.locator_key, []).append(index)
    for old_index, old in old_remaining:
        if old_index in matched_old:
            continue
        candidates = [index for index in new_by_key.get(old.locator_key, []) if index not in used_new]
        if not candidates:
            continue
        equal = [index for index in candidates if next_locators[index].content_hash == old.content_hash]
        chosen = (equal or candidates)[0]
        new = next_locators[chosen]
        if old.content_hash == new.content_hash:
            if old.span.start_byte == new.span.start_byte and old.span.end_byte == new.span.end_byte:
                changes.append(NodeChange("unchanged", old, new))
            else:
                changes.append(NodeChange("moved", old, new))
                invalidated.add(str(old.node_id))
        else:
            changes.append(NodeChange("modified", old, new))
            invalidated.add(str(old.node_id))
        used_new.add(chosen)
        matched_old.add(old_index)

    # 4. unique content-hash match elsewhere
    new_by_hash: dict[str, list[int]] = {}
    for index, locator in enumerate(next_locators):
        if index in used_new:
            continue
        new_by_hash.setdefault(locator.content_hash.value, []).append(index)
    for old_index, old in old_remaining:
        if old_index in matched_old:
            continue
        candidates = new_by_hash.get(old.content_hash.value, [])
        if len(candidates) == 1 and candidates[0] not in used_new:
            chosen = candidates[0]
            changes.append(NodeChange("moved", old, next_locators[chosen]))
            invalidated.add(str(old.node_id))
            used_new.add(chosen)
            matched_old.add(old_index)

    for old_index, old in old_remaining:
        if old_index not in matched_old:
            changes.append(NodeChange("removed", old, None))
            invalidated.add(str(old.node_id))
    for new_index, new in enumerate(next_locators):
        if new_index not in used_new:
            changes.append(NodeChange("added", None, new))

    denominator = max(1, len(previous))
    ratio = len(matched_old) / denominator
    skeleton_changed = _heading_skeleton(previous) != _heading_skeleton(next_locators)
    fallback = ratio < 0.70 or skeleton_changed
    reason = "heading_skeleton_changed" if skeleton_changed else "low_match_ratio" if ratio < 0.70 else ""
    if fallback:
        invalidated = {str(locator.node_id) for locator in previous}
        reusable = []

    return IncrementalPlan(
        previous_digest=previous[0].content_hash.value if previous else "",
        next_digest=next_locators[0].content_hash.value if next_locators else "",
        changes=tuple(changes),
        invalidated_node_ids=tuple(sorted(invalidated)),
        reusable_node_ids=tuple(sorted(reusable)),
        reuse_ratio=ratio,
        fallback_full_rebuild=fallback,
        reason_code=reason,
    )


def plan_to_payload(plan: IncrementalPlan) -> dict[str, object]:
    return {
        "previous_digest": plan.previous_digest,
        "next_digest": plan.next_digest,
        "changes": [
            {
                "kind": change.kind,
                "old": str(change.old.node_id) if change.old is not None else None,
                "new": str(change.new.node_id) if change.new is not None else None,
                "old_hash": change.old.content_hash.value if change.old is not None else None,
                "new_hash": change.new.content_hash.value if change.new is not None else None,
            }
            for change in plan.changes
        ],
        "invalidated_node_ids": list(plan.invalidated_node_ids),
        "reusable_node_ids": list(plan.reusable_node_ids),
        "reuse_ratio": plan.reuse_ratio,
        "fallback_full_rebuild": plan.fallback_full_rebuild,
        "reason_code": plan.reason_code,
    }
