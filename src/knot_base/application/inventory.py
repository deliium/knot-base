"""Read-only inventory use case. Validation only; no filesystem access."""

from __future__ import annotations

from pathlib import Path

from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.vault import (
    InventoryRules,
    InventoryStats,
    VaultInventory,
    inventory_digest,
    inventory_to_payload,
)
from knot_base.ports import VaultInventoryProvider


def scan_inventory(
    provider: VaultInventoryProvider,
    root: Path,
    rules: InventoryRules,
) -> Result[VaultInventory]:
    if not root.is_absolute():
        return err("INVALID_ARGUMENT")
    scanned = provider.scan(root, rules)
    if not isinstance(scanned, Ok):
        return scanned
    inventory = scanned.value
    try:
        VaultInventory(
            schema_version=inventory.schema_version,
            entries=inventory.entries,
            diagnostics=inventory.diagnostics,
            git_head=inventory.git_head,
            git_dirty=inventory.git_dirty,
            complete=inventory.complete,
        )
        inventory_digest(inventory)
    except ValueError:
        return err("INTERNAL")
    if any(entry.path.value.startswith("/") for entry in inventory.entries):
        return err("INTERNAL")
    return ok(inventory)


def inventory_summary(inventory: VaultInventory) -> dict[str, object]:
    stats: InventoryStats = inventory.stats
    return stats.to_payload()


def inventory_payload(inventory: VaultInventory) -> dict[str, object]:
    return inventory_to_payload(inventory)
