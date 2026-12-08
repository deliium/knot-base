from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

from tests.compiler_support import ATLAS_ID, COMPILER_VAULT

from knot_base import cli

GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
}


def invoke(args: list[str], home: Path) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_STATE_HOME": str(home / "state"),
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
    }
    with (
        mock.patch.dict(os.environ, env, clear=True),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    environment = {**os.environ, **GIT_ENV}
    for args in (
        ["-c", "init.defaultBranch=main", "init", "-q"],
        ["config", "user.name", "Fixture"],
        ["config", "user.email", "fixture@example.invalid"],
    ):
        subprocess.run(["git", *args], cwd=path, check=True, capture_output=True, env=environment)
    (path / "README").write_text("cache\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True, env=environment)
    subprocess.run(["git", "commit", "-qm", "seed"], cwd=path, check=True, capture_output=True, env=environment)
    return path


def _config(home: Path, vault: Path, cache: Path, *, scope: str = "a" * 64) -> None:
    config_dir = home / "config" / "knot-base"
    config_dir.mkdir(parents=True, exist_ok=True)
    config = config_dir / "config.toml"
    config.write_text(
        f'schema_version = 1\n[vault]\nroot = "{vault}"\n[cache]\ncheckout = "{cache}"\nscope_id = "{scope}"\n',
        encoding="utf-8",
    )
    config.chmod(0o600)


def test_cache_status_is_disabled_by_default(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    code, stdout, stderr = invoke(["cache", "status", "--json"], home)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["state"] == "disabled"


def test_cache_populate_and_gc_are_explicit_and_immutable(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = tmp_path / "vault"
    shutil.copytree(COMPILER_VAULT, vault)
    cache = _repo(tmp_path / "cache")
    _config(home, vault, cache)

    code, stdout, stderr = invoke(["cache", "status", "--json"], home)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["state"] == "enabled"

    code, stdout, stderr = invoke(
        ["cache", "populate", "--note", str(ATLAS_ID), "--json"],
        home,
    )
    assert code == 0, stderr
    result = json.loads(stdout)["result"]
    assert len(result["key"]) == 64
    objects = list((cache / "objects").rglob("manifest.json"))
    assert len(objects) == 1

    code, stdout, stderr = invoke(["cache", "gc", "--json"], home)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"

    code, stdout, stderr = invoke(["cache", "gc", "--dry-run", "--json"], home)
    assert code == 0, stderr
    report = json.loads(stdout)["result"]
    assert report["dry_run"] is True
    assert report["stored"] == 1
    assert report["deleted"] == 0


def test_cache_config_requires_both_fields(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = tmp_path / "vault"
    vault.mkdir()
    config_dir = home / "config" / "knot-base"
    config_dir.mkdir(parents=True)
    (config_dir / "config.toml").write_text(
        f'schema_version = 1\n[vault]\nroot = "{vault}"\n[cache]\nscope_id = "{"a" * 64}"\n',
        encoding="utf-8",
    )
    code, stdout, _stderr = invoke(["cache", "status", "--json"], home)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_CONFIG"


def test_cache_transfer_between_clones_and_corruption_fallback(tmp_path: Path) -> None:
    home_a = tmp_path / "home-a"
    home_a.mkdir()
    vault = tmp_path / "vault"
    shutil.copytree(COMPILER_VAULT, vault)
    cache_a = _repo(tmp_path / "cache-a")
    _config(home_a, vault, cache_a)
    code, _stdout, stderr = invoke(["cache", "populate", "--note", str(ATLAS_ID), "--json"], home_a)
    assert code == 0, stderr
    environment = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "add", "-A"], cwd=cache_a, check=True, capture_output=True, env=environment)
    subprocess.run(["git", "commit", "-qm", "object"], cwd=cache_a, check=True, capture_output=True, env=environment)
    cache_b = tmp_path / "cache-b"
    subprocess.run(
        ["git", "clone", "-q", "--no-local", "--branch", "main", str(cache_a), str(cache_b)],
        check=True,
        capture_output=True,
        env=environment,
    )
    home_b = tmp_path / "home-b"
    home_b.mkdir()
    _config(home_b, vault, cache_b)
    code, stdout, stderr = invoke(["cache", "status", "--json"], home_b)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["objects"] == 1
    code, _stdout, stderr = invoke(["cache", "populate", "--note", str(ATLAS_ID), "--json"], home_b)
    assert code == 0, stderr
    payload = next((cache_b / "objects").rglob("payload.json"))
    payload.write_bytes(b"corrupt")
    code, stdout, _stderr = invoke(["cache", "populate", "--note", str(ATLAS_ID), "--json"], home_b)
    assert code != 0
    assert json.loads(stdout)["error"]["code"] in {"IO_FAILURE", "DESTINATION_CONFLICT"}


def test_cache_hit_and_fallback_are_consumed_by_search_diagnostics(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = tmp_path / "vault"
    shutil.copytree(COMPILER_VAULT, vault)
    cache = _repo(tmp_path / "cache")
    _config(home, vault, cache)

    code, _stdout, stderr = invoke(["index", "build", "--vault", str(vault), "--json"], home)
    assert code == 0, stderr
    code, stdout, stderr = invoke(["search", "Atlas", "--level", "l1", "--vault", str(vault), "--json"], home)
    assert code == 0, stderr
    rows = json.loads(stdout)["result"]["source_block_coverage"]
    assert rows and all(row["source"] == "miss" for row in rows)

    code, _stdout, stderr = invoke(["cache", "populate", "--note", str(ATLAS_ID), "--json"], home)
    assert code == 0, stderr
    code, stdout, stderr = invoke(["search", "Atlas", "--level", "l1", "--vault", str(vault), "--json"], home)
    assert code == 0, stderr
    rows = json.loads(stdout)["result"]["source_block_coverage"]
    assert any(row["source"] == "hit" for row in rows)

    payload = next((cache / "objects").rglob("payload.json"))
    payload.write_bytes(b"corrupt")
    code, stdout, stderr = invoke(["search", "Atlas", "--level", "l1", "--vault", str(vault), "--json"], home)
    assert code == 0, stderr
    rows = json.loads(stdout)["result"]["source_block_coverage"]
    assert any(row["source"] == "fallback" for row in rows)
