"""Owner-private review intent and audit storage under XDG state.

The store records prior human intent only. It never mints a permit and is never
Git-synchronized.
"""

from __future__ import annotations

from knot_base.domain.identity import CacheKey, ProposalId
from knot_base.domain.results import Err, Result, err, ok
from knot_base.ports import DerivedArtifactStore

MAX_REVIEW_RECORD_BYTES = 64 * 1024
MAX_REVISION_BYTES = 2 * 1024 * 1024


def _head_key(proposal_id: ProposalId) -> CacheKey:
    return CacheKey(f"review/{proposal_id}/head")


def _lock_key(proposal_id: ProposalId) -> CacheKey:
    return CacheKey(f"review/{proposal_id}/lock")


class JsonReviewStateStore:
    def __init__(self, store: DerivedArtifactStore) -> None:
        self._store = store

    def load(self, proposal_id: ProposalId) -> Result[dict[str, object] | None]:
        return self._store.read_json(_head_key(proposal_id), MAX_REVIEW_RECORD_BYTES)

    def compare_and_swap(
        self,
        proposal_id: ProposalId,
        expected_sequence: int | None,
        payload: dict[str, object],
    ) -> Result[None]:
        try:
            with self._store.lock(_lock_key(proposal_id)):
                current = self._store.read_json(_head_key(proposal_id), MAX_REVIEW_RECORD_BYTES)
                if isinstance(current, Err):
                    return current
                actual = current.value.get("sequence") if current.value is not None else None
                if actual != expected_sequence:
                    return err("STALE_REVISION")
                return self._store.write_json(
                    _head_key(proposal_id),
                    payload,
                    max_bytes=MAX_REVIEW_RECORD_BYTES,
                )
        except FileExistsError:
            return err("BUSY")
        except OSError:
            return err("IO_FAILURE")

    def append_audit(self, proposal_id: ProposalId, payload: dict[str, object]) -> Result[None]:
        sequence = payload.get("sequence")
        if type(sequence) is not int or sequence < 0:
            return err("INVALID_ARGUMENT")
        key = CacheKey(f"review/{proposal_id}/audit/{sequence:010d}")
        return self._store.write_json(key, payload, max_bytes=MAX_REVIEW_RECORD_BYTES)

    def write_revision(self, proposal_id: ProposalId, revision: int, payload: dict[str, object]) -> Result[None]:
        return self._store.write_json(
            CacheKey(f"review/{proposal_id}/revisions/{revision:010d}/change"),
            payload,
            max_bytes=MAX_REVISION_BYTES,
        )

    def read_revision(self, proposal_id: ProposalId, revision: int) -> Result[dict[str, object] | None]:
        return self._store.read_json(
            CacheKey(f"review/{proposal_id}/revisions/{revision:010d}/change"),
            MAX_REVISION_BYTES,
        )

    def write_projection(self, proposal_id: ProposalId, revision: int, payload: dict[str, object]) -> Result[None]:
        return self._store.write_json(
            CacheKey(f"review/{proposal_id}/revisions/{revision:010d}/projection"),
            payload,
            max_bytes=MAX_REVISION_BYTES,
        )

    def read_projection(self, proposal_id: ProposalId, revision: int) -> Result[dict[str, object] | None]:
        return self._store.read_json(
            CacheKey(f"review/{proposal_id}/revisions/{revision:010d}/projection"),
            MAX_REVISION_BYTES,
        )

    def list_heads(self) -> Result[tuple[dict[str, object], ...]]:
        keys = self._store.list_keys(CacheKey("review"))
        if isinstance(keys, Err):
            return keys
        heads: list[dict[str, object]] = []
        for key in keys.value:
            if not str(key).endswith("/head"):
                continue
            payload = self._store.read_json(key, MAX_REVIEW_RECORD_BYTES)
            if isinstance(payload, Err):
                return payload
            if payload.value is not None:
                heads.append(payload.value)
        return ok(tuple(sorted(heads, key=lambda item: str(item.get("proposal_id", "")))))

    def history(self, proposal_id: ProposalId) -> Result[tuple[dict[str, object], ...]]:
        keys = self._store.list_keys(CacheKey(f"review/{proposal_id}/audit"))
        if isinstance(keys, Err):
            return keys
        events: list[dict[str, object]] = []
        for key in keys.value:
            payload = self._store.read_json(key, MAX_REVIEW_RECORD_BYTES)
            if isinstance(payload, Err):
                return payload
            if payload.value is not None:
                events.append(payload.value)
        return ok(tuple(events))


__all__ = ["JsonReviewStateStore"]
