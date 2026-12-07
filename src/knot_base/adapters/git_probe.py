"""Git probe adapter over the runtime helper."""

from __future__ import annotations

from pathlib import Path

from knot_base.domain.git import GitState
from knot_base.domain.results import Result
from knot_base.runtime.git_state import probe_git


class RuntimeGitProbe:
    def probe(self, root: Path) -> Result[GitState]:
        return probe_git(root)
