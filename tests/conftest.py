from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import settings as hypothesis_settings

# Property tests must be reproducible in CI and must not persist example databases.
hypothesis_settings.register_profile("knot-base-deterministic", derandomize=True, database=None)
hypothesis_settings.load_profile("knot-base-deterministic")

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "vault"
MANIFEST_PATH = Path(__file__).parent / "fixtures" / "vault-manifest.json"


def copy_fixture(destination: Path) -> Path:
    shutil.copytree(FIXTURE_ROOT, destination)
    return destination


def manifest() -> dict[str, object]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def file_hashes(root: Path, *, exclude: set[str] | None = None) -> dict[str, str]:
    excluded = exclude or set()
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if not path.is_file():
            continue
        if any(relative == item or relative.startswith(item + "/") for item in excluded):
            continue
        hashes[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


@pytest.fixture
def fixture_vault(tmp_path: Path) -> Iterator[Path]:
    destination = tmp_path / "vault"
    copy_fixture(destination)
    yield destination


@pytest.fixture
def vault_manifest() -> dict[str, object]:
    return manifest()


@pytest.fixture
def deterministic_env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir()
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg-config"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg-cache"),
        "XDG_DATA_HOME": str(tmp_path / "xdg-data"),
        "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
        "TZ": "UTC",
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
    }
