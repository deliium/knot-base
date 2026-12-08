"""Read-only doctor diagnostics. No writes, subprocesses or sockets.

SQLite/FTS5 is an admitted public-domain component (ADR 0009); the check only probes an
in-memory virtual table to prove the local runtime actually exposes FTS5.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from knot_base.domain.results import Err, Ok, Result, err
from knot_base.runtime.paths import XdgPaths, check_isolated, discover, identify_vault, validate_app_dirs
from knot_base.runtime.settings import Settings, load_settings

Status = Literal["ok", "skipped", "failed"]

CHECK_IDS = ("python", "linux", "xdg", "config", "vault", "network", "fts5", "index")


@dataclass(frozen=True, slots=True)
class CheckResult:
    id: str
    status: Status
    code: str | None = None


@dataclass(frozen=True, slots=True)
class DoctorReport:
    checks: tuple[CheckResult, ...]
    outcome: Result[None]

    @property
    def ok(self) -> bool:
        return isinstance(self.outcome, Ok)

    @property
    def error_code(self) -> str | None:
        return None if isinstance(self.outcome, Ok) else self.outcome.error.code


def _finish(checks: list[CheckResult], index: int, code: str) -> DoctorReport:
    checks[index] = CheckResult(CHECK_IDS[index], "failed", code)
    for position in range(index + 1, len(CHECK_IDS)):
        checks[position] = CheckResult(CHECK_IDS[position], "skipped", "NOT_RUN")
    return DoctorReport(tuple(checks), err(code))


def _fts5_check() -> CheckResult:
    """Prove the running interpreter exposes SQLite FTS5 without writing anything."""

    try:
        import sqlite3

        connection = sqlite3.connect(":memory:")
        try:
            connection.execute("CREATE VIRTUAL TABLE kb_fts_probe USING fts5(body)")
            connection.execute("INSERT INTO kb_fts_probe(body) VALUES ('probe')")
            row = connection.execute("SELECT body FROM kb_fts_probe WHERE kb_fts_probe MATCH 'probe'").fetchone()
        finally:
            connection.close()
    except Exception:
        return CheckResult("fts5", "failed", "UNAVAILABLE")
    if not row:
        return CheckResult("fts5", "failed", "UNAVAILABLE")
    return CheckResult("fts5", "ok")


IndexProbe = Callable[[Path, XdgPaths, Settings], tuple[Status, str | None]]


def inspect(
    env: Mapping[str, str],
    home: Path,
    vault_override: Path | None,
    platform: str,
    *,
    index_probe: IndexProbe | None = None,
) -> DoctorReport:
    checks = [CheckResult(check_id, "skipped", "NOT_RUN") for check_id in CHECK_IDS]

    python_ok = sys.version_info >= (3, 12) and sys.implementation.name == "cpython"
    checks[0] = CheckResult("python", "ok" if python_ok else "failed", None if python_ok else "UNAVAILABLE")
    if not python_ok:
        return _finish(checks, 0, "UNAVAILABLE")

    checks[1] = CheckResult("linux", "ok")
    if not platform.startswith("linux"):
        return _finish(checks, 1, "UNAVAILABLE")

    discovery = discover(env, home)
    if isinstance(discovery, Err):
        return _finish(checks, 2, discovery.error.code)
    paths = discovery.value
    app_check = validate_app_dirs(paths)
    if isinstance(app_check, Err):
        return _finish(checks, 2, app_check.error.code)
    checks[2] = CheckResult("xdg", "ok")

    settings_result = load_settings(paths, vault_override)
    if isinstance(settings_result, Err):
        return _finish(checks, 3, settings_result.error.code)
    settings: Settings = settings_result.value
    checks[3] = CheckResult("config", "ok")
    checks[5] = CheckResult("network", "skipped", "DISABLED" if not settings.allow_remote else "NOT_AVAILABLE")
    checks[6] = _fts5_check()

    if settings.vault_root is None:
        checks[4] = CheckResult("vault", "skipped", "NO_VAULT_SELECTED")
        checks[7] = CheckResult("index", "skipped", "NO_VAULT_SELECTED")
        return DoctorReport(tuple(checks), Ok(None))

    identity = identify_vault(settings.vault_root)
    if isinstance(identity, Err):
        return _finish(checks, 4, identity.error.code)
    isolation = check_isolated(paths, identity.value.root)
    if isinstance(isolation, Err):
        return _finish(checks, 4, isolation.error.code)
    checks[4] = CheckResult("vault", "ok")
    if index_probe is None:
        checks[7] = CheckResult("index", "skipped", "NOT_MEASURED")
    else:
        status, code = index_probe(identity.value.root, paths, settings)
        checks[7] = CheckResult("index", status, code)
    return DoctorReport(tuple(checks), Ok(None))
