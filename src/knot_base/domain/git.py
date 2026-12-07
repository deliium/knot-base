"""Read-only Git observation values."""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.identity import VaultRelativePath

GIT_UNAVAILABLE_REASONS = frozenset(
    {"not_a_repository", "git_missing", "timeout", "output_truncated", "invalid_output"}
)


def _valid_head(value: str) -> bool:
    return len(value) in {40, 64} and all(char in "0123456789abcdef" for char in value)


@dataclass(frozen=True, slots=True)
class GitState:
    available: bool
    head: str | None
    branch: str | None
    dirty: bool | None
    changed_paths: tuple[VaultRelativePath, ...]
    truncated: bool = False
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.head is not None and not _valid_head(self.head):
            raise ValueError("git head must be a lowercase object id")
        if list(self.changed_paths) != sorted(self.changed_paths):
            raise ValueError("changed paths must be sorted")
        if self.reason is not None and self.reason not in GIT_UNAVAILABLE_REASONS:
            raise ValueError("unknown git unavailability reason")


def intersects_paths(state: GitState, paths: tuple[VaultRelativePath, ...]) -> bool:
    if not state.available or not state.changed_paths:
        return False
    changed = {path.value for path in state.changed_paths}
    return any(path.value in changed for path in paths)
