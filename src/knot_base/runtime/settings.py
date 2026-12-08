"""Local configuration loading and validation."""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from knot_base.domain.compilation import InferenceProfile
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.limits import MAX_CONFIG_EXCLUDES
from knot_base.domain.results import Err, Ok, Result, err
from knot_base.runtime.paths import XdgPaths
from knot_base.runtime.safe_read import open_root, read_optional_config
from knot_base.runtime.transaction_fs import (
    ensure_directory,
    fsync_directory,
    open_subdirectory,
    write_noreplace,
)

MAX_CONFIG_BYTES = 64 * 1024
ALLOWED_TOP_LEVEL = {"schema_version", "vault", "network", "compiler", "cache"}
ALLOWED_VAULT_KEYS = {"root", "exclude", "include_obsidian"}
ALLOWED_COMPILER_KEYS = {"inference"}
ALLOWED_CACHE_KEYS = {"checkout", "scope_id"}
ALLOWED_INFERENCE_KEYS = {
    "backend",
    "base_origin",
    "model",
    "model_revision",
    "max_input_bytes",
    "max_output_tokens",
    "credential_env",
    "max_requests",
    "max_cost_micros",
    "cost_micros_per_request",
    "cost_micros_per_output_token",
}
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


@dataclass(frozen=True, slots=True)
class Settings:
    schema_version: int = 1
    vault_root: Path | None = None
    allow_remote: bool = False
    exclude: tuple[VaultRelativePath, ...] = ()
    include_obsidian: bool = False
    compiler_inference: InferenceProfile | None = None
    cache_checkout: Path | None = None
    cache_scope_id: str | None = None


def _validate_origin(backend: str, raw: str) -> bool:
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.query or parsed.fragment:
        return False
    if parsed.path not in {"", "/", "/v1"}:
        return False
    if backend == "openai-local":
        return parsed.scheme in {"http", "https"} and parsed.hostname in _LOOPBACK_HOSTS
    return parsed.scheme == "https" and parsed.hostname not in _LOOPBACK_HOSTS


def _parse_inference(value: object, allow_remote: bool) -> Result[InferenceProfile | None]:
    if value is None:
        return Ok(None)
    if not isinstance(value, dict) or not _validate_table(value, ALLOWED_INFERENCE_KEYS):
        return err("INVALID_CONFIG")
    backend = value.get("backend")
    base_origin = value.get("base_origin")
    model = value.get("model")
    revision = value.get("model_revision")
    if not isinstance(backend, str) or backend not in {"openai-local", "deepseek"}:
        return err("INVALID_CONFIG")
    if not isinstance(base_origin, str) or not _validate_origin(backend, base_origin):
        return err("INVALID_CONFIG")
    if not isinstance(model, str) or not model.strip() or len(model) > 256:
        return err("INVALID_CONFIG")
    if not isinstance(revision, str) or not revision.strip() or len(revision) > 256:
        return err("INVALID_CONFIG")
    credential_env = value.get("credential_env")
    if credential_env is not None and (
        not isinstance(credential_env, str)
        or not credential_env
        or not all(char.isalnum() or char == "_" for char in credential_env)
        or len(credential_env) > 128
    ):
        return err("INVALID_CONFIG")
    limits: dict[str, int] = {}
    for key, default, upper in (
        ("max_input_bytes", 8 * 1024, 8 * 1024),
        ("max_output_tokens", 1024, 1024),
        ("max_requests", 2, 4),
        ("max_cost_micros", 0, 2_000_000_000),
        ("cost_micros_per_request", 0, 2_000_000_000),
        ("cost_micros_per_output_token", 0, 2_000_000_000),
    ):
        raw_limit = value.get(key, default)
        if type(raw_limit) is not int or raw_limit < 0 or raw_limit > upper:
            return err("INVALID_CONFIG")
        limits[key] = raw_limit
    if limits["max_input_bytes"] <= 0 or limits["max_output_tokens"] <= 0 or limits["max_requests"] <= 0:
        return err("INVALID_CONFIG")
    if backend == "deepseek" and (
        not allow_remote
        or limits["max_cost_micros"] <= 0
        or limits["cost_micros_per_request"] + limits["cost_micros_per_output_token"] <= 0
    ):
        return err("INVALID_CONFIG")
    return Ok(
        InferenceProfile(
            name=cast("Literal['openai-local', 'deepseek']", backend),
            base_origin=base_origin,
            model=model,
            model_revision=revision,
            max_input_bytes=limits["max_input_bytes"],
            max_output_tokens=limits["max_output_tokens"],
            credential_env=credential_env,
            max_requests=limits["max_requests"],
            max_cost_micros=limits["max_cost_micros"],
            cost_micros_per_request=limits["cost_micros_per_request"],
            cost_micros_per_output_token=limits["cost_micros_per_output_token"],
        )
    )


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

    compiler_value = parsed.get("compiler", {})
    if not isinstance(compiler_value, dict) or not _validate_table(compiler_value, ALLOWED_COMPILER_KEYS):
        return err("INVALID_CONFIG")
    inference = _parse_inference(compiler_value.get("inference"), allow_remote)
    if isinstance(inference, Err):
        return inference

    cache_value = parsed.get("cache", {})
    if not isinstance(cache_value, dict) or not _validate_table(cache_value, ALLOWED_CACHE_KEYS):
        return err("INVALID_CONFIG")
    cache_checkout: Path | None = None
    cache_scope_id: str | None = None
    if cache_value:
        raw_checkout = cache_value.get("checkout")
        raw_scope = cache_value.get("scope_id")
        if not isinstance(raw_checkout, str) or not Path(raw_checkout).is_absolute():
            return err("INVALID_CONFIG")
        if (
            not isinstance(raw_scope, str)
            or len(raw_scope) != 64
            or any(char not in "0123456789abcdef" for char in raw_scope)
        ):
            return err("INVALID_CONFIG")
        cache_checkout = Path(raw_checkout)
        cache_scope_id = raw_scope
    return Ok(
        Settings(
            schema_version=1,
            vault_root=vault_root,
            allow_remote=allow_remote,
            exclude=tuple(sorted(exclude)),
            include_obsidian=include_obsidian,
            compiler_inference=inference.value,
            cache_checkout=cache_checkout,
            cache_scope_id=cache_scope_id,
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
                compiler_inference=settings.compiler_inference,
                cache_checkout=settings.cache_checkout,
                cache_scope_id=settings.cache_scope_id,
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
        "cache_enabled": settings.cache_checkout is not None,
    }


def _ensure_absolute_directory(path: Path) -> Result[None]:
    if not path.is_absolute() or ".." in path.parts:
        return err("INVALID_ARGUMENT")
    try:
        descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return err("IO_FAILURE")
    try:
        for part in path.parts[1:]:
            ensured = ensure_directory(descriptor, part)
            if isinstance(ensured, Err):
                return ensured
            child = open_subdirectory(descriptor, part)
            if isinstance(child, Err):
                return child
            os.close(descriptor)
            descriptor = child.value
        return Ok(None)
    finally:
        os.close(descriptor)


def write_settings_vault(paths: XdgPaths, vault_root: Path) -> Result[str]:
    """Atomically create ``config.toml`` selecting an existing vault root.

    This never clobbers an existing file: re-selection is handled by the caller.
    The write is limited to the vault root; no vault, Git or knowledge data is
    initialized.
    """

    if not vault_root.is_absolute() or ".." in vault_root.parts:
        return err("INVALID_ARGUMENT")
    config_dir = paths.config
    ensured = _ensure_absolute_directory(config_dir)
    if isinstance(ensured, Err):
        return ensured
    encoded_root = json.dumps(str(vault_root), ensure_ascii=True)
    content = f"schema_version = 1\n\n[vault]\nroot = {encoded_root}\n".encode()
    try:
        with open_root(config_dir) as descriptor:
            written = write_noreplace(descriptor, "config.toml", content)
            if isinstance(written, Err):
                if written.error.code == "DESTINATION_CONFLICT":
                    return err("INVALID_CONFIG")
                return written
            synced = fsync_directory(descriptor)
            if isinstance(synced, Err):
                return synced
    except OSError:
        return err("IO_FAILURE")
    return Ok("written")
