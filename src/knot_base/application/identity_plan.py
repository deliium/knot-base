"""Identity report and inert draft orchestration."""

from __future__ import annotations

from pathlib import Path

from knot_base.domain.identity import CacheKey, VaultFingerprint, VaultRelativePath
from knot_base.domain.identity_report import (
    IdentityDraftSet,
    UuidFactory,
    classify_identities,
    draft_set_to_payload,
    plan_identity_drafts,
)
from knot_base.domain.limits import MAX_MANIFEST_JSON_BYTES
from knot_base.domain.markdown import Frontmatter
from knot_base.domain.results import Err, Error, Ok, Result, ok
from knot_base.domain.vault import VaultInventory, inventory_digest
from knot_base.ports import DerivedArtifactStore, GitProbe


def build_identity_plan(
    inventory: VaultInventory,
    frontmatter_by_path: tuple[tuple[VaultRelativePath, Frontmatter | None], ...],
    *,
    id_factory: UuidFactory,
) -> Result[IdentityDraftSet]:
    report = classify_identities(inventory, frontmatter_by_path)
    draft_set = plan_identity_drafts(report, inventory, inventory.git_head, id_factory)
    return ok(draft_set)


def publish_identity_drafts(
    store: DerivedArtifactStore,
    vault: VaultFingerprint,
    root: Path,
    inventory: VaultInventory,
    draft_set: IdentityDraftSet,
    *,
    git_probe: GitProbe | None = None,
) -> Result[str | None]:
    """Publish an inert draft set after base, Git and byte revalidation.

    The caller may retry once with a freshly inventoried vault after STALE_REVISION.
    """

    if not draft_set.drafts:
        return ok(None)
    current_digest = inventory_digest(inventory).value
    if current_digest != draft_set.inventory_digest:
        return Err(Error("STALE_REVISION"))
    hashes = {entry.path.value: entry.content_hash for entry in inventory.entries}
    for draft in draft_set.drafts:
        current_hash = hashes.get(draft.path.value)
        if current_hash is None or current_hash != draft.base_note_hash:
            return Err(Error("STALE_REVISION"))
    note_paths = tuple(entry.path for entry in inventory.entries if entry.kind == "note")
    if git_probe is not None:
        probed = git_probe.probe(root)
        if not isinstance(probed, Ok):
            return Err(Error("STALE_REVISION"))
        state = probed.value
        if state.truncated:
            return Err(Error("STALE_REVISION"))
        if not state.available and state.reason != "not_a_repository":
            return Err(Error("STALE_REVISION"))
        changed = {path.value for path in state.changed_paths}
        if any(path.value in changed for path in note_paths):
            return Err(Error("STALE_REVISION"))
    relative_dir = f"drafts/identities/{draft_set.inventory_digest}"
    key = CacheKey(f"{relative_dir}/set")
    try:
        with store.lock(CacheKey(f"locks/identities/{vault.value}/{draft_set.inventory_digest}")):
            written = store.write_json(key, draft_set_to_payload(draft_set), max_bytes=MAX_MANIFEST_JSON_BYTES)
    except FileExistsError:
        return Err(Error("BUSY"))
    if not isinstance(written, Ok):
        return written
    return ok(relative_dir)
