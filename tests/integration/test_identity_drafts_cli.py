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


def test_ids_dry_run_writes_nothing(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# no id\n", encoding="utf-8")
    data = tmp_path / "data"
    code, stdout, _ = invoke(["vault", "ids", "--vault", str(vault), "--json"], tmp_path, XDG_DATA_HOME=str(data))
    assert code == 0
    payload = json.loads(stdout)
    assert payload["draft_count"] == 1
    assert payload["drafts_written"] is False
    assert payload["no_apply"] is True
    assert not (data / "knot-base").exists()


def test_ids_write_drafts_stays_under_xdg(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# no id\n", encoding="utf-8")
    data = tmp_path / "data"
    code, stdout, _ = invoke(
        ["vault", "ids", "--vault", str(vault), "--json", "--write-drafts"],
        tmp_path,
        XDG_DATA_HOME=str(data),
    )
    assert code == 0
    payload = json.loads(stdout)
    assert payload["drafts_written"] is True
    assert payload["drafts_relative_dir"] is not None
    assert not Path(payload["drafts_relative_dir"]).is_absolute()
    written = data / "knot-base" / payload["drafts_relative_dir"] / "set"
    assert written.exists()
    content = json.loads(written.read_text(encoding="utf-8"))
    assert content["no_apply"] is True
    assert (vault / "a.md").read_text(encoding="utf-8") == "# no id\n"
