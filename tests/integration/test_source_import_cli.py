from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from knot_base import cli


def invoke(args: list[str], home: Path, **env: str) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    values = {"HOME": str(home)}
    values.update(env)
    with (
        mock.patch.dict(os.environ, values, clear=True),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def test_markdown_dry_run_writes_nothing(tmp_path: Path) -> None:
    source = tmp_path / "note.md"
    source.write_text("# Title\n\nBody\n", encoding="utf-8")
    data = tmp_path / "data"
    code, stdout, _ = invoke(
        ["source", "import", "--file", str(source), "--media-type", "auto", "--dry-run", "--json"],
        tmp_path,
        XDG_DATA_HOME=str(data),
    )
    assert code == 0
    payload = json.loads(stdout)
    assert payload["dry_run"] is True
    assert payload["blocks"] >= 1
    assert str(tmp_path) not in stdout
    assert not (data / "knot-base").exists()


def test_persisted_import_stages_once_and_is_idempotent(tmp_path: Path) -> None:
    source = tmp_path / "note.md"
    source.write_text("# Title\n\nBody\n", encoding="utf-8")
    data = tmp_path / "data"
    first_code, first, _ = invoke(
        ["source", "import", "--file", str(source), "--dry-run", "--json"],
        tmp_path,
        XDG_DATA_HOME=str(data),
    )
    second_code, second, _ = invoke(
        ["source", "import", "--file", str(source), "--json"],
        tmp_path,
        XDG_DATA_HOME=str(data),
    )
    assert first_code == second_code == 0
    assert json.loads(first)["source"] == json.loads(second)["source"]
    assert (data / "knot-base").exists()


def test_html_import_drops_active_content(tmp_path: Path) -> None:
    source = tmp_path / "page.html"
    source.write_text("<script>alert('x')</script><h1>Title</h1>", encoding="utf-8")
    code, stdout, _ = invoke(["source", "import", "--file", str(source), "--dry-run", "--json"], tmp_path)
    assert code == 0
    codes = [item["code"] for item in json.loads(stdout)["diagnostics"]]
    assert "active_content_dropped" in codes


def test_pdf_is_refused_in_both_modes(tmp_path: Path) -> None:
    source = tmp_path / "document.pdf"
    source.write_bytes(b"%PDF-1.7\n")
    data = tmp_path / "data"
    for extra in (["--dry-run"], []):
        code, stdout, _ = invoke(
            ["source", "import", "--file", str(source), "--json", *extra],
            tmp_path,
            XDG_DATA_HOME=str(data),
        )
        assert code == 3
        assert json.loads(stdout)["error"]["code"] == "UNAVAILABLE"
    assert not (data / "knot-base").exists()


def test_relative_file_is_invalid(tmp_path: Path) -> None:
    code, stdout, _ = invoke(["source", "import", "--file", "relative.md", "--json"], tmp_path)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"
