from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import uuid
from pathlib import Path
from unittest import mock

import pytest

from knot_base import cli
from knot_base.runtime import doctor as doctor_module

CHECK_IDS = ["python", "linux", "xdg", "config", "vault", "network", "fts5", "index"]


def snapshot(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            result[str(path.relative_to(root)) + "/"] = "dir"
    return result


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


def test_doctor_without_config_is_success_and_read_only(tmp_path: Path) -> None:
    before = snapshot(tmp_path)
    code, stdout, stderr = invoke(["doctor", "--json"], tmp_path)
    assert code == 0
    assert stderr == ""
    payload = json.loads(stdout)
    assert set(payload) == {"schema_version", "ok", "checks", "error"}
    assert payload["schema_version"] == 1
    assert payload["ok"] is True
    assert payload["error"] is None
    assert [check["id"] for check in payload["checks"]] == CHECK_IDS
    statuses = {check["id"]: check["status"] for check in payload["checks"]}
    assert statuses == {
        "python": "ok",
        "linux": "ok",
        "xdg": "ok",
        "config": "ok",
        "vault": "skipped",
        "network": "skipped",
        "fts5": "ok",
        "index": "skipped",
    }
    assert snapshot(tmp_path) == before


def test_doctor_text_output_is_stable(tmp_path: Path) -> None:
    code, stdout, _ = invoke(["doctor"], tmp_path)
    assert code == 0
    lines = stdout.splitlines()
    assert lines[0] == "python: ok"
    assert "vault: skipped (NO_VAULT_SELECTED)" in lines
    assert lines[-1] == "OK"


def test_doctor_with_valid_vault_and_opt_in(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "Note.md").write_text("# Note\n", encoding="utf-8")
    write_config(tmp_path, f'schema_version = 1\n[vault]\nroot = "{vault}"\n[network]\nallow_remote = true\n')
    before = snapshot(tmp_path)
    code, stdout, stderr = invoke(["doctor", "--json"], tmp_path)
    assert code == 0
    assert stderr == ""
    payload = json.loads(stdout)
    statuses = {check["id"]: (check["status"], check["code"]) for check in payload["checks"]}
    assert statuses["vault"] == ("ok", None)
    assert statuses["network"] == ("skipped", "NOT_AVAILABLE")
    assert statuses["fts5"] == ("ok", None)
    assert statuses["index"] == ("skipped", "INDEX_MISSING")
    assert snapshot(tmp_path) == before


def test_malformed_config_reports_typed_error(tmp_path: Path) -> None:
    write_config(tmp_path, "schema_version = 99\n")
    code, stdout, stderr = invoke(["doctor", "--json"], tmp_path)
    assert code == 2
    assert str(tmp_path) not in stderr
    assert "INVALID_CONFIG" in stderr
    payload = json.loads(stdout)
    assert payload["ok"] is False
    assert set(payload["error"]) == {"code", "retryable", "correlation_id", "message"}
    assert payload["error"]["code"] == "INVALID_CONFIG"
    assert payload["error"]["retryable"] is False
    assert uuid.UUID(payload["error"]["correlation_id"]).version == 4
    statuses = {check["id"]: (check["status"], check["code"]) for check in payload["checks"]}
    assert statuses["config"] == ("failed", "INVALID_CONFIG")
    assert statuses["vault"] == ("skipped", "NOT_RUN")


def test_relative_override_is_invalid_argument(tmp_path: Path) -> None:
    code, stdout, _ = invoke(["doctor", "--json", "--vault", "relative"], tmp_path)
    assert code == 2
    payload = json.loads(stdout)
    assert payload["error"]["code"] == "INVALID_ARGUMENT"


def test_symlinked_vault_is_unsafe(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    code, stdout, _ = invoke(["doctor", "--json", "--vault", str(link)], tmp_path)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "UNSAFE_PATH"


def test_missing_vault_is_not_found(tmp_path: Path) -> None:
    code, stdout, _ = invoke(["doctor", "--json", "--vault", str(tmp_path / "missing")], tmp_path)
    assert code == 3
    assert json.loads(stdout)["error"]["code"] == "NOT_FOUND"


def test_unsupported_platform_stops_before_config_read(tmp_path: Path) -> None:
    with (
        mock.patch("sys.platform", "win32"),
        mock.patch.object(doctor_module, "load_settings", side_effect=AssertionError("config must not be read")),
    ):
        code, stdout, _ = invoke(["doctor", "--json"], tmp_path)
    assert code == 3
    payload = json.loads(stdout)
    assert payload["error"]["code"] == "UNAVAILABLE"
    statuses = {check["id"]: (check["status"], check["code"]) for check in payload["checks"]}
    assert statuses["linux"] == ("failed", "UNAVAILABLE")
    assert statuses["xdg"] == ("skipped", "NOT_RUN")


def test_syntax_error_emits_no_json(tmp_path: Path) -> None:
    code, stdout, stderr = invoke(["doctor", "--not-an-option"], tmp_path)
    assert code == 2
    assert stdout == ""
    assert "usage:" in stderr


def test_doctor_does_not_open_sockets(tmp_path: Path) -> None:
    with mock.patch("socket.socket", side_effect=AssertionError("network access attempted")):
        code, _, _ = invoke(["doctor", "--json"], tmp_path)
    assert code == 0


def test_verbose_logs_are_stderr_only_and_secret_free(tmp_path: Path) -> None:
    code, stdout, stderr = invoke(["doctor", "--json", "--verbose"], tmp_path)
    assert code == 0
    json.loads(stdout)
    assert "request_id" in stderr
    assert str(tmp_path) not in stderr
    assert "swordfish" not in stderr
    assert "\x1b" not in stderr


def test_no_duplicate_log_handlers_across_invocations(tmp_path: Path) -> None:
    invoke(["doctor", "--verbose"], tmp_path)
    import logging

    logger = logging.getLogger("knot_base")
    assert len(logger.handlers) == 1


@pytest.mark.parametrize(
    "body,expected",
    [
        ("schema_version = 1\n", {"vault": ("skipped", "NO_VAULT_SELECTED")}),
    ],
)
def test_config_without_vault(tmp_path: Path, body: str, expected: dict[str, tuple[str, str]]) -> None:
    write_config(tmp_path, body)
    code, stdout, _ = invoke(["doctor", "--json"], tmp_path)
    assert code == 0
    statuses = {check["id"]: (check["status"], check["code"]) for check in json.loads(stdout)["checks"]}
    for key, value in expected.items():
        assert statuses[key] == value


def test_doctor_reports_current_and_stale_index_without_writes(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    note = vault / "Note.md"
    note.write_text("# Note\n\nAlpha evidence.\n", encoding="utf-8")
    write_config(tmp_path, f'schema_version = 1\n[vault]\nroot = "{vault}"\n')
    assert invoke(["index", "build", "--vault", str(vault), "--json"], tmp_path)[0] == 0
    before = snapshot(tmp_path)
    code, stdout, _stderr = invoke(["doctor", "--json"], tmp_path)
    assert code == 0
    checks = {check["id"]: check for check in json.loads(stdout)["checks"]}
    assert (checks["index"]["status"], checks["index"]["code"]) == ("ok", None)
    assert checks["index"]["next_action"] is None
    assert snapshot(tmp_path) == before

    note.write_text("# Note\n\nChanged evidence.\n", encoding="utf-8")
    code, stdout, _stderr = invoke(["doctor", "--json"], tmp_path)
    assert code == 0
    checks = {check["id"]: check for check in json.loads(stdout)["checks"]}
    assert (checks["index"]["status"], checks["index"]["code"]) == ("skipped", "INDEX_STALE")
    assert "index refresh" in checks["index"]["next_action"]
