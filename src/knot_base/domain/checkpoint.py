"""Scan checkpoint values bound to a checkout and inventory revision."""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.identity import VaultRelativePath

CHECKPOINT_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class CheckpointRecord:
    path: VaultRelativePath
    artifact_key: str
    artifact_digest: str


@dataclass(frozen=True, slots=True)
class ScanCheckpoint:
    schema_version: int
    vault_fingerprint: str
    inventory_digest: str
    parser_version: str
    rules_digest: str
    completed: tuple[CheckpointRecord, ...]
    failed: tuple[VaultRelativePath, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != CHECKPOINT_SCHEMA_VERSION:
            raise ValueError("unsupported checkpoint schema version")
        if len(self.vault_fingerprint) != 64 or len(self.inventory_digest) != 64:
            raise ValueError("checkpoint digests must be 64 characters")
        if not self.parser_version.strip() or not self.rules_digest:
            raise ValueError("checkpoint versions are required")
        if list(self.completed) != sorted(self.completed, key=lambda item: item.path.value):
            raise ValueError("checkpoint records must be sorted")
        if len({record.path.value for record in self.completed}) != len(self.completed):
            raise ValueError("checkpoint records must be unique")
        if list(self.failed) != sorted(self.failed):
            raise ValueError("failed paths must be sorted")


def checkpoint_to_payload(checkpoint: ScanCheckpoint) -> dict[str, object]:
    return {
        "schema_version": checkpoint.schema_version,
        "vault_fingerprint": checkpoint.vault_fingerprint,
        "inventory_digest": checkpoint.inventory_digest,
        "parser_version": checkpoint.parser_version,
        "rules_digest": checkpoint.rules_digest,
        "completed": [
            {"path": record.path.value, "artifact_key": record.artifact_key, "artifact_digest": record.artifact_digest}
            for record in checkpoint.completed
        ],
        "failed": [path.value for path in checkpoint.failed],
    }


def checkpoint_from_payload(payload: object) -> ScanCheckpoint:
    if not isinstance(payload, dict):
        raise ValueError("malformed checkpoint")
    completed_payload = payload.get("completed", [])
    failed_payload = payload.get("failed", [])
    if not isinstance(completed_payload, list) or not isinstance(failed_payload, list):
        raise ValueError("malformed checkpoint records")
    completed = tuple(
        CheckpointRecord(
            VaultRelativePath(str(item["path"])),
            str(item["artifact_key"]),
            str(item["artifact_digest"]),
        )
        for item in completed_payload
    )
    return ScanCheckpoint(
        schema_version=int(payload["schema_version"]),
        vault_fingerprint=str(payload["vault_fingerprint"]),
        inventory_digest=str(payload["inventory_digest"]),
        parser_version=str(payload["parser_version"]),
        rules_digest=str(payload["rules_digest"]),
        completed=completed,
        failed=tuple(VaultRelativePath(str(path)) for path in failed_payload),
    )
