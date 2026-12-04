"""XDG discovery and per-checkout identity. No directories are created here."""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from knot_base.domain.identity import VaultFingerprint
from knot_base.domain.results import Ok, Result, err

APP_NAME = "knot-base"


@dataclass(frozen=True, slots=True)
class XdgPaths:
    config: Path
    cache: Path
    data: Path
    state: Path
    runtime: Path | None

    def app_bases(self) -> tuple[Path, ...]:
        return tuple(path for path in (self.config, self.cache, self.data, self.state) if path is not None)


@dataclass(frozen=True, slots=True)
class VaultIdentity:
    root: Path
    fingerprint: VaultFingerprint
    device: int
    inode: int


def _absolute(value: str | None) -> bool:
    if not value:
        return False
    return Path(value).is_absolute()


def _base(env: Mapping[str, str], key: str, home: Path, default: str) -> Path:
    raw = env.get(key)
    if _absolute(raw):
        return Path(raw)  # type: ignore[arg-type]
    return home / default


def _usable_runtime(raw: str | None) -> Path | None:
    if not _absolute(raw):
        return None
    candidate = Path(raw)  # type: ignore[arg-type]
    try:
        metadata = os.stat(candidate)
    except OSError:
        return None
    if not stat.S_ISDIR(metadata.st_mode):
        return None
    if metadata.st_uid != os.getuid():
        return None
    if metadata.st_mode & 0o077:
        return None
    return candidate


def discover(env: Mapping[str, str], home: Path) -> Result[XdgPaths]:
    if not isinstance(home, Path) or not home.is_absolute():
        return err("INVALID_CONFIG")
    return Ok(
        XdgPaths(
            config=_base(env, "XDG_CONFIG_HOME", home, ".config") / APP_NAME,
            cache=_base(env, "XDG_CACHE_HOME", home, ".cache") / APP_NAME,
            data=_base(env, "XDG_DATA_HOME", home, ".local/share") / APP_NAME,
            state=_base(env, "XDG_STATE_HOME", home, ".local/state") / APP_NAME,
            runtime=_usable_runtime(env.get("XDG_RUNTIME_DIR")),
        )
    )


def _symlink_in_path(path: Path) -> bool:
    current = Path(path.anchor) if path.anchor else Path()
    for part in path.parts[1:] if path.anchor else path.parts:
        current = current / part
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        if stat.S_ISLNK(metadata.st_mode):
            return True
    return False


def identify_vault(root: Path) -> Result[VaultIdentity]:
    if not isinstance(root, Path) or not root.is_absolute():
        return err("INVALID_ARGUMENT")
    if ".." in root.parts:
        return err("UNSAFE_PATH")
    if _symlink_in_path(root):
        return err("UNSAFE_PATH")
    try:
        metadata = os.stat(root)
    except FileNotFoundError:
        return err("NOT_FOUND")
    except OSError:
        return err("IO_FAILURE")
    if not stat.S_ISDIR(metadata.st_mode):
        return err("UNSAFE_PATH")
    try:
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return err("UNSAFE_PATH")
    try:
        pinned = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    if not stat.S_ISDIR(pinned.st_mode):
        return err("UNSAFE_PATH")
    canonical = Path(os.path.normpath(root))
    return Ok(
        VaultIdentity(
            root=canonical,
            fingerprint=VaultFingerprint.for_root(canonical),
            device=pinned.st_dev,
            inode=pinned.st_ino,
        )
    )


def validate_app_dirs(paths: XdgPaths) -> Result[None]:
    for base in paths.app_bases():
        try:
            metadata = os.lstat(base)
        except FileNotFoundError:
            continue
        except OSError:
            return err("UNSAFE_PATH")
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            return err("UNSAFE_PATH")
        if metadata.st_uid != os.getuid():
            return err("UNSAFE_PATH")
    return Ok(None)


def check_isolated(paths: XdgPaths, vault: Path) -> Result[None]:
    try:
        vault_resolved = vault.resolve(strict=False)
        bases = [base.resolve(strict=False) for base in paths.app_bases()]
    except OSError:
        return err("IO_FAILURE")
    for base in bases:
        if base == vault_resolved:
            return err("UNSAFE_PATH")
        if base.is_relative_to(vault_resolved) or vault_resolved.is_relative_to(base):
            return err("UNSAFE_PATH")
    return Ok(None)
