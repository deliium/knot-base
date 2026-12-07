from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from knot_base import cli


def snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def invoke(args: list[str], home: Path) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with (
        mock.patch.dict(os.environ, {"HOME": str(home)}, clear=True),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def write_config(home: Path, body: str) -> None:
    config_dir = home / ".config" / "knot-base"
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "config.toml"
    path.write_text(body, encoding="utf-8")
    path.chmod(0o600)


def test_inspect_json_is_read_only_and_repeatable(tmp_path: Path, fixture_vault: Path) -> None:
    vault = fixture_vault
    before = snapshot(vault)
    code, stdout, stderr = invoke(["vault", "inspect", "--vault", str(vault), "--json"], tmp_path)
    assert code == 0
    assert stderr == ""
    payload = json.loads(stdout)
    assert payload["ok"] is True
    assert payload["command"] == "vault_inspect"
    assert payload["schema_version"] == 1
    assert payload["stats"]["notes"] == 2
    assert payload["stats"]["attachments"] >= 1
    assert payload["error"] is None
    assert str(tmp_path) not in stdout

    second_code, second_stdout, _ = invoke(["vault", "inspect", "--vault", str(vault), "--json"], tmp_path)
    assert second_code == 0
    assert second_stdout == stdout
    assert snapshot(vault) == before


def test_inspect_text_output(tmp_path: Path, fixture_vault: Path) -> None:
    vault = fixture_vault
    code, stdout, _ = invoke(["vault", "inspect", "--vault", str(vault)], tmp_path)
    assert code == 0
    assert "notes: 2" in stdout
    assert "git: none (unknown)" in stdout
    assert str(tmp_path) not in stdout


def test_inspect_respects_configured_exclusions(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "private").mkdir(parents=True)
    (vault / ".obsidian").mkdir()
    (vault / "private" / "secret.md").write_text("# secret", encoding="utf-8")
    (vault / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
    (vault / "keep.md").write_text("# keep", encoding="utf-8")
    write_config(
        tmp_path,
        f'schema_version = 1\n[vault]\nroot = "{vault}"\nexclude = ["private"]\ninclude_obsidian = true\n',
    )
    code, stdout, _ = invoke(["vault", "inspect", "--json"], tmp_path)
    assert code == 0
    payload = json.loads(stdout)
    assert payload["stats"]["notes"] == 1
    assert payload["stats"]["metadata"] == 1


def test_inspect_include_obsidian_flag(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
    (vault / "keep.md").write_text("# keep", encoding="utf-8")
    code, stdout, _ = invoke(
        ["vault", "inspect", "--vault", str(vault), "--json", "--include-obsidian"],
        tmp_path,
    )
    assert code == 0
    assert json.loads(stdout)["stats"]["metadata"] == 1


def test_inspect_rejects_malformed_config(tmp_path: Path) -> None:
    write_config(tmp_path, "schema_version = 1\n[vault]\nexclude = ['../escape']\n")
    code, stdout, _ = invoke(["vault", "inspect", "--json"], tmp_path)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_CONFIG"


def test_inspect_requires_a_root(tmp_path: Path) -> None:
    code, stdout, _ = invoke(["vault", "inspect", "--json"], tmp_path)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"


def test_inspect_rejects_relative_and_missing_and_symlinked_roots(tmp_path: Path) -> None:
    code, stdout, _ = invoke(["vault", "inspect", "--vault", "relative", "--json"], tmp_path)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"

    code, stdout, _ = invoke(["vault", "inspect", "--vault", str(tmp_path / "missing"), "--json"], tmp_path)
    assert code == 3
    assert json.loads(stdout)["error"]["code"] == "NOT_FOUND"

    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    code, stdout, _ = invoke(["vault", "inspect", "--vault", str(link), "--json"], tmp_path)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "UNSAFE_PATH"


def test_inspect_links_summary(tmp_path: Path, fixture_vault: Path) -> None:
    code, stdout, _ = invoke(["vault", "inspect", "--vault", str(fixture_vault), "--json", "--links"], tmp_path)
    assert code == 0
    payload = json.loads(stdout)
    assert payload["links"]["resolved"] >= 1
    assert payload["links"]["broken"] >= 1


def test_inspect_verbose_logs_stay_on_stderr(tmp_path: Path, fixture_vault: Path) -> None:
    vault = fixture_vault
    code, stdout, stderr = invoke(["vault", "inspect", "--vault", str(vault), "--json", "--verbose"], tmp_path)
    assert code == 0
    json.loads(stdout)
    assert "command_started" in stderr
    assert str(tmp_path) not in stderr
