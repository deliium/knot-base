from pathlib import Path

import pytest

from knot_base.domain.results import Err, Ok
from knot_base.runtime.paths import (
    check_isolated,
    discover,
    identify_vault,
    validate_app_dirs,
)
from knot_base.runtime.settings import load_settings


def paths_for(home: Path, env: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
    result = discover(env or {}, home)
    assert isinstance(result, Ok)
    return result.value


def make_config(home: Path, body: str, *, mode: int = 0o600) -> Path:
    config_dir = home / ".config" / "knot-base"
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "config.toml"
    path.write_text(body, encoding="utf-8")
    path.chmod(mode)
    return path


def test_defaults_are_home_scoped(tmp_path: Path) -> None:
    paths = paths_for(tmp_path)
    assert paths.config == tmp_path / ".config" / "knot-base"
    assert paths.cache == tmp_path / ".cache" / "knot-base"
    assert paths.data == tmp_path / ".local" / "share" / "knot-base"
    assert paths.state == tmp_path / ".local" / "state" / "knot-base"
    assert paths.runtime is None
    assert not paths.config.exists()


def test_absolute_overrides_and_relative_overrides(tmp_path: Path) -> None:
    env = {
        "XDG_CONFIG_HOME": str(tmp_path / "abs-config"),
        "XDG_CACHE_HOME": "relative-cache",
        "XDG_DATA_HOME": str(tmp_path / "abs-data"),
        "XDG_STATE_HOME": "",
    }
    paths = paths_for(tmp_path, env)
    assert paths.config == tmp_path / "abs-config" / "knot-base"
    assert paths.cache == tmp_path / ".cache" / "knot-base"
    assert paths.data == tmp_path / "abs-data" / "knot-base"
    assert paths.state == tmp_path / ".local" / "state" / "knot-base"


def test_runtime_directory_requires_private_ownership(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    accepted = paths_for(tmp_path, {"XDG_RUNTIME_DIR": str(runtime)})
    assert accepted.runtime == runtime
    runtime.chmod(0o755)
    rejected = paths_for(tmp_path, {"XDG_RUNTIME_DIR": str(runtime)})
    assert rejected.runtime is None
    relative = paths_for(tmp_path, {"XDG_RUNTIME_DIR": "relative"})
    assert relative.runtime is None


def test_discovery_is_independent_of_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = paths_for(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    second = paths_for(tmp_path)
    assert first == second


def test_fingerprints_are_per_root(tmp_path: Path) -> None:
    one = tmp_path / "one"
    two = tmp_path / "two"
    one.mkdir()
    two.mkdir()
    first = identify_vault(one)
    second = identify_vault(two)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value.fingerprint != second.value.fingerprint
    moved = tmp_path / "moved"
    one.rename(moved)
    moved_identity = identify_vault(moved)
    assert isinstance(moved_identity, Ok)
    assert moved_identity.value.fingerprint != first.value.fingerprint


def test_identify_vault_rejects_bad_roots(tmp_path: Path) -> None:
    relative = identify_vault(Path("relative"))
    assert isinstance(relative, Err) and relative.error.code == "INVALID_ARGUMENT"
    missing = identify_vault(tmp_path / "missing")
    assert isinstance(missing, Err) and missing.error.code == "NOT_FOUND"
    file_root = tmp_path / "file"
    file_root.write_text("x", encoding="utf-8")
    assert isinstance(identify_vault(file_root), Err)
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    linked = identify_vault(link)
    assert isinstance(linked, Err) and linked.error.code == "UNSAFE_PATH"


def test_identity_uses_pinned_root_descriptor(tmp_path: Path) -> None:
    root = tmp_path / "vault"
    root.mkdir()
    result = identify_vault(root)
    assert isinstance(result, Ok)
    metadata = root.stat()
    assert result.value.device == metadata.st_dev
    assert result.value.inode == metadata.st_ino


def test_overlapping_runtime_and_vault_are_rejected(tmp_path: Path) -> None:
    paths = paths_for(tmp_path)
    vault = tmp_path / ".local" / "share"
    vault.mkdir(parents=True)
    assert isinstance(check_isolated(paths, vault), Err)
    assert isinstance(check_isolated(paths, tmp_path / ".cache" / "knot-base" / "vault"), Err)


def test_symlinked_app_child_is_rejected(tmp_path: Path) -> None:
    paths = paths_for(tmp_path)
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    paths.config.symlink_to(outside, target_is_directory=True)
    result = validate_app_dirs(paths)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_absent_config_is_normal(tmp_path: Path) -> None:
    paths = paths_for(tmp_path)
    result = load_settings(paths, None)
    assert isinstance(result, Ok)
    assert result.value.vault_root is None
    assert result.value.allow_remote is False


def test_valid_config_and_override(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    override = tmp_path / "override"
    override.mkdir()
    make_config(
        tmp_path,
        f'schema_version = 1\n[vault]\nroot = "{vault}"\n[network]\nallow_remote = true\n',
    )
    paths = paths_for(tmp_path)
    result = load_settings(paths, None)
    assert isinstance(result, Ok)
    assert result.value.vault_root == vault
    assert result.value.allow_remote is True

    superseded = load_settings(paths, override)
    assert isinstance(superseded, Ok)
    assert superseded.value.vault_root == override
    assert superseded.value.allow_remote is True


def test_relative_override_is_rejected(tmp_path: Path) -> None:
    result = load_settings(paths_for(tmp_path), Path("relative"))
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_ARGUMENT"


def test_vault_excludes_and_obsidian_opt_in(tmp_path: Path) -> None:
    make_config(
        tmp_path,
        'schema_version = 1\n[vault]\nexclude = ["private", "build/out"]\ninclude_obsidian = true\n',
    )
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Ok)
    assert [entry.value for entry in result.value.exclude] == ["build/out", "private"]
    assert result.value.include_obsidian is True


@pytest.mark.parametrize(
    "body",
    [
        'schema_version = 1\n[vault]\nexclude = [".git"]\n',
        'schema_version = 1\n[vault]\nexclude = [".obsidian"]\n',
        'schema_version = 1\n[vault]\nexclude = ["/absolute"]\n',
        'schema_version = 1\n[vault]\nexclude = ["../up"]\n',
        'schema_version = 1\n[vault]\nexclude = "private"\n',
        'schema_version = 1\n[vault]\ninclude_obsidian = "yes"\n',
    ],
)
def test_invalid_vault_exclusions_are_rejected(tmp_path: Path, body: str) -> None:
    make_config(tmp_path, body)
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_CONFIG"


def test_exclude_count_is_public(tmp_path: Path) -> None:
    from knot_base.runtime.settings import settings_to_public

    make_config(tmp_path, 'schema_version = 1\n[vault]\nexclude = ["private"]\n')
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Ok)
    public = settings_to_public(result.value)
    assert public["exclude_count"] == 1
    assert public["include_obsidian"] is False


@pytest.mark.parametrize(
    "body",
    [
        "schema_version = 2\n",
        "schema_version = 1\nunknown = true\n",
        "schema_version = 1\n[vault]\nroot = 'relative/path'\n",
        "schema_version = 1\n[vault]\nunexpected = 1\n",
        "schema_version = 1\n[network]\nallow_remote = 'yes'\n",
        "schema_version = 1\n[network]\nother = true\n",
        "not valid toml [[[",
    ],
)
def test_invalid_config_is_rejected(tmp_path: Path, body: str) -> None:
    make_config(tmp_path, body)
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_CONFIG"


def test_config_must_be_owner_private(tmp_path: Path) -> None:
    make_config(tmp_path, "schema_version = 1\n", mode=0o666)
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_oversized_config_is_rejected(tmp_path: Path) -> None:
    body = "schema_version = 1\n#" + ("x" * (64 * 1024)) + "\n"
    make_config(tmp_path, body)
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_ARGUMENT"


def test_symlinked_config_dir_and_file_are_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "config.toml").write_text("schema_version = 1\n", encoding="utf-8")
    config_parent = tmp_path / ".config"
    config_parent.mkdir()
    (config_parent / "knot-base").symlink_to(outside, target_is_directory=True)
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"

    (config_parent / "knot-base").unlink()
    config_dir = config_parent / "knot-base"
    config_dir.mkdir()
    (config_dir / "config.toml").symlink_to(outside / "config.toml")
    result = load_settings(paths_for(tmp_path), None)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"
