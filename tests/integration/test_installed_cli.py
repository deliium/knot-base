from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest
from tests.conftest import file_hashes

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.slow


def build_wheel(tmp_path: Path) -> Path:
    configured = os.environ.get("KB_WHEEL")
    if configured:
        return Path(configured)
    dist = tmp_path / "dist"
    subprocess.run(
        [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(dist), str(ROOT)],
        check=True,
        capture_output=True,
        text=True,
    )
    wheels = sorted(dist.glob("knot_base-*.whl"))
    assert len(wheels) == 1
    return wheels[0]


def installed_env(home: Path, block_dir: Path | None = None) -> dict[str, str]:
    environment = {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONNOUSERSITE": "1",
        "PIP_CONFIG_FILE": os.devnull,
    }
    if block_dir is not None:
        environment["PYTHONPATH"] = str(block_dir)
    return environment


def run(command: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=env, check=False, capture_output=True, text=True)


def make_runtime_venv(tmp_path: Path, wheel: Path) -> Path:
    runtime = tmp_path / "runtime"
    subprocess.run([sys.executable, "-m", "venv", str(runtime)], check=True, capture_output=True)
    python = runtime / "bin" / "python"
    subprocess.run(
        [str(python), "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)],
        check=True,
        capture_output=True,
    )
    return runtime


def test_installed_wheel_is_clean_offline_and_uses_the_entry_point(tmp_path: Path) -> None:
    wheel = build_wheel(tmp_path)
    wheel_hash = hashlib.sha256(wheel.read_bytes()).hexdigest()
    runtime = make_runtime_venv(tmp_path, wheel)
    python = runtime / "bin" / "python"
    kb = runtime / "bin" / "kb"
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    home = scratch / "home"
    home.mkdir()
    env = installed_env(home)

    help_result = run([str(kb), "--help"], cwd=scratch, env=env)
    assert help_result.returncode == 0, help_result.stderr
    assert "usage: kb" in help_result.stdout
    assert "doctor" in help_result.stdout
    assert "compile" in help_result.stdout

    compile_help = run([str(kb), "compile", "--help"], cwd=scratch, env=env)
    assert compile_help.returncode == 0, compile_help.stderr
    assert "preview" in compile_help.stdout and "stage" in compile_help.stdout and "show" in compile_help.stdout

    version_result = run([str(kb), "version"], cwd=scratch, env=env)
    assert version_result.returncode == 0
    version = version_result.stdout.strip()
    assert version == "0.1.0"

    doctor = run([str(kb), "doctor", "--json"], cwd=scratch, env=env)
    assert doctor.returncode == 0, doctor.stderr
    payload = json.loads(doctor.stdout)
    assert payload["ok"] is True
    assert payload["schema_version"] == 1

    vault = scratch / "vault"
    shutil.copytree(ROOT / "tests" / "fixtures" / "vault", vault)
    before = file_hashes(vault)
    vault_doctor = run([str(kb), "doctor", "--json", "--vault", str(vault)], cwd=scratch, env=env)
    assert vault_doctor.returncode == 0, vault_doctor.stderr
    statuses = {check["id"]: check["status"] for check in json.loads(vault_doctor.stdout)["checks"]}
    assert statuses["vault"] == "ok"
    assert file_hashes(vault) == before

    origin = (
        "import importlib.metadata, pathlib, sys\n"
        "import knot_base\n"
        "purelib = pathlib.Path(sys.argv[1]).resolve()\n"
        "module = pathlib.Path(knot_base.__file__).resolve()\n"
        "assert module.is_relative_to(purelib), (module, purelib)\n"
        "dist = importlib.metadata.distribution('knot-base')\n"
        "entry = next(item for item in dist.entry_points if item.group == 'console_scripts' and item.name == 'kb')\n"
        "assert entry.value == 'knot_base.cli:main', entry.value\n"
        "assert dist.version == '0.1.0'\n"
        "import base64, hashlib\n"
        "for file in dist.files or []:\n"
        "    if str(file).startswith('knot_base/') and file.hash is not None:\n"
        "        target = dist.locate_file(file)\n"
        "        digest = base64.urlsafe_b64encode(hashlib.new(file.hash.mode, target.read_bytes()).digest())\n"
        "        digest = digest.rstrip(b'=').decode()\n"
        "        assert digest == file.hash.value, str(file)\n"
    )
    purelib = subprocess.run(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    origin_result = run([str(python), "-c", origin, purelib], cwd=scratch, env=env)
    assert origin_result.returncode == 0, origin_result.stderr

    no_dev = run(
        [
            str(python),
            "-c",
            "import importlib.util, sys; "
            "assert importlib.util.find_spec('pytest') is None; "
            "assert importlib.util.find_spec('slipcover') is None; "
            "assert importlib.util.find_spec('tests') is None; "
            "import knot_base.cli",
        ],
        cwd=scratch,
        env=env,
    )
    assert no_dev.returncode == 0, no_dev.stderr

    check = run([str(python), "-m", "pip", "check"], cwd=scratch, env=env)
    assert check.returncode == 0, check.stdout + check.stderr
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == wheel_hash

    if os.environ.get("KB_EXPECT_NETNS") == "1":
        interfaces = run(
            [str(python), "-c", "import socket; print(','.join(sorted(name for _, name in socket.if_nameindex())))"],
            cwd=scratch,
            env=env,
        )
        assert interfaces.stdout.strip() == "lo", interfaces.stdout


def test_pytest_process_uses_the_installed_package_in_ci() -> None:
    if os.environ.get("KB_EXPECT_INSTALLED") != "1":
        pytest.skip("installed-wheel CI assertion only")
    import knot_base

    module = Path(knot_base.__file__).resolve()
    purelib = Path(sysconfig.get_paths()["purelib"]).resolve()
    assert module.is_relative_to(purelib), (module, purelib)
    assert not module.is_relative_to(ROOT), module


def test_qualified_run_exposes_sqlite_fts5() -> None:
    if os.environ.get("KB_EXPECT_FTS5") != "1":
        pytest.skip("qualified FTS5 runtime profile only")
    import sqlite3

    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("CREATE VIRTUAL TABLE probe USING fts5(body)")
        connection.execute("INSERT INTO probe(body) VALUES ('ok')")
        assert connection.execute("SELECT body FROM probe WHERE probe MATCH 'ok'").fetchone() == ("ok",)
    finally:
        connection.close()
