"""Local configuration loading and validation."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.limits import MAX_CONFIG_EXCLUDES
from knot_base.domain.results import Err, Ok, Result, err
from knot_base.runtime.paths import XdgPaths
from knot_base.runtime.safe_read import read_optional_config

MAX_CONFIG_BYTES = 64 * 1024
ALLOWED_TOP_LEVEL = {"schema_version", "vault", "network"}
ALLOWED_VAULT_KEYS = {"root", "exclude", "include_obsidian"}


@dataclass(frozen=True, slots=True)
class Settings:
    schema_version: int = 1
    vault_root: Path | None = None
    allow_remote: bool = False
    exclude: tuple[VaultRelativePath, ...] = ()
    include_obsidian: bool = False


def _validate_table(value: object, allowed: set[str]) -> bool:
    return isinstance(value, dict) and all(isinstance(key, str) and key in allowed for key in value)


def _parse(raw: bytes) -> Result[Settings]:
    try:
        parsed = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return err("INVALID_CONFIG")
    if not isinstance(parsed, dict) or not all(key in ALLOWED_TOP_LEVEL for key in parsed):
        return err("INVALID_CONFIG")
    if parsed.get("schema_version") != 1:
        return err("INVALID_CONFIG")

    vault_value = parsed.get("vault", {})
    if not isinstance(vault_value, dict) or not _validate_table(vault_value, ALLOWED_VAULT_KEYS):
        return err("INVALID_CONFIG")
    vault_root: Path | None = None
    if "root" in vault_value:
        root = vault_value["root"]
        if not isinstance(root, str) or not Path(root).is_absolute():
            return err("INVALID_CONFIG")
        vault_root = Path(root)

    excludes_value = vault_value.get("exclude", [])
    if not isinstance(excludes_value, list) or len(excludes_value) > MAX_CONFIG_EXCLUDES:
        return err("INVALID_CONFIG")
    exclude: list[VaultRelativePath] = []
    for raw_exclude in excludes_value:
        if not isinstance(raw_exclude, str):
            return err("INVALID_CONFIG")
        try:
            parsed_exclude = VaultRelativePath(raw_exclude)
        except ValueError:
            return err("INVALID_CONFIG")
        if parsed_exclude.value.split("/")[0] in {".git", ".obsidian"}:
            return err("INVALID_CONFIG")
        exclude.append(parsed_exclude)

    include_obsidian = vault_value.get("include_obsidian", False)
    if not isinstance(include_obsidian, bool):
        return err("INVALID_CONFIG")

    network_value = parsed.get("network", {})
    if not isinstance(network_value, dict) or not _validate_table(network_value, {"allow_remote"}):
        return err("INVALID_CONFIG")
    allow_remote = network_value.get("allow_remote", False)
    if not isinstance(allow_remote, bool):
        return err("INVALID_CONFIG")
    return Ok(
        Settings(
            schema_version=1,
            vault_root=vault_root,
            allow_remote=allow_remote,
            exclude=tuple(sorted(exclude)),
            include_obsidian=include_obsidian,
        )
    )


def load_settings(paths: XdgPaths, vault_override: Path | None) -> Result[Settings]:
    if vault_override is not None and not vault_override.is_absolute():
        return err("INVALID_ARGUMENT")

    raw = read_optional_config(paths.config, limit=MAX_CONFIG_BYTES)
    if isinstance(raw, Err):
        return raw
    if raw.value is None:
        return Ok(Settings(vault_root=vault_override))

    parsed = _parse(raw.value)
    if isinstance(parsed, Err):
        return parsed
    settings = parsed.value
    if vault_override is not None:
        return Ok(
            Settings(
                vault_root=vault_override,
                allow_remote=settings.allow_remote,
                exclude=settings.exclude,
                include_obsidian=settings.include_obsidian,
            )
        )
    return parsed


def settings_to_public(settings: Settings) -> dict[str, Any]:
    return {
        "schema_version": settings.schema_version,
        "vault_selected": settings.vault_root is not None,
        "allow_remote": settings.allow_remote,
        "exclude_count": len(settings.exclude),
        "include_obsidian": settings.include_obsidian,
    }
