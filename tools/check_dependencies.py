#!/usr/bin/env python3
"""Fail-closed dependency and license gate for Knot Base.

The gate uses only the Python standard library so it can run before any candidate
distribution is imported. It never fetches from the network and never executes code
from a wheel; wheels are inspected as ZIP data.
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.parser
import hashlib
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ALLOWED_ROLES = {"runtime", "build", "dev", "platform", "bootstrap", "vendored"}
SYSTEM_NATIVE_LIBS = {
    "libc.so.6",
    "libm.so.6",
    "libpthread.so.0",
    "libdl.so.2",
    "librt.so.1",
    "libgcc_s.so.1",
    "libstdc++.so.6",
    "ld-linux-x86-64.so.2",
    "ld-linux-aarch64.so.1",
    "libutil.so.1",
}
BLOCKED_LICENSES = {"", "NOASSERTION", "NONE"}
TOKEN_RE = re.compile(r"^[A-Za-z0-9.+-]+$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
LOCK_RE = re.compile(r"^(?P<name>[A-Za-z0-9_.-]+)==(?P<version>[^\s]+)\s+--hash=sha256:(?P<hash>[0-9a-f]{64})$")
CLASSIFIER_LICENSE_MAP = {
    "MIT License": "MIT",
    "Apache Software License": "Apache-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "BSD License": "BSD-2-Clause",
}


@dataclass(frozen=True, slots=True)
class GateIssue:
    code: str
    subject: str
    detail: str

    def format(self) -> str:
        return f"ERROR [{self.code}] {self.subject}: {self.detail}"


@dataclass(frozen=True, slots=True)
class LockEntry:
    name: str
    version: str
    sha256: str


def normalize_name(value: str) -> str:
    """PEP 503 normalization."""
    return re.sub(r"[-_.]+", "-", value).lower()


def parse_lock(text: str) -> dict[str, LockEntry]:
    entries: dict[str, LockEntry] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = LOCK_RE.match(line)
        if match is None:
            raise ValueError(f"invalid lock line {lineno}")
        name = normalize_name(match.group("name"))
        entries[name] = LockEntry(
            name=match.group("name"),
            version=match.group("version"),
            sha256=match.group("hash"),
        )
    return entries


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    return value


def split_expression(expression: str) -> list[str]:
    return [part.strip() for part in re.split(r"\s+(?:OR|AND)\s+", expression) if part.strip()]


def _normalize_license(value: str) -> str:
    value = value.strip()
    for suffix in (" License", " license"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
    mapping = {
        "apache 2.0": "Apache-2.0",
        "apache-2.0": "Apache-2.0",
        "mit": "MIT",
        "bsd-2-clause": "BSD-2-Clause",
        "mpl-2.0": "MPL-2.0",
        "psf-2.0": "PSF-2.0",
        "lgpl-3.0-only": "LGPL-3.0-only",
    }
    return mapping.get(value.lower(), value)


def validate_spdx(declared: str, concluded: str, *, exception_reviewed: bool) -> list[str]:
    """Return human-readable license-expression errors (empty when valid)."""
    errors: list[str] = []
    declared = declared.strip()
    concluded = concluded.strip()
    if declared.upper() in BLOCKED_LICENSES or declared.startswith("LicenseRef-"):
        errors.append("declared SPDX expression is unknown or unasserted")
    if concluded.upper() in BLOCKED_LICENSES or concluded.startswith("LicenseRef-"):
        errors.append("concluded SPDX expression is unknown or unasserted")
    if errors:
        return errors

    if " WITH " in declared:
        base = declared.partition(" WITH ")[0]
        if not exception_reviewed:
            errors.append("WITH exception was not explicitly reviewed")
        if _normalize_license(concluded.split(" WITH ")[0]) != _normalize_license(base):
            errors.append("concluded expression does not match the WITH base term")
        return errors

    branches = split_expression(declared)
    for token in branches + split_expression(concluded):
        if not TOKEN_RE.match(token):
            errors.append(f"invalid SPDX token: {token!r}")

    if " OR " in declared:
        allowed = {_normalize_license(branch) for branch in branches}
        if " OR " in concluded:
            errors.append("OR expression must select exactly one reviewed branch")
        elif _normalize_license(concluded) not in allowed:
            errors.append("concluded expression is not one of the declared OR branches")
    elif " AND " in declared:
        required = {_normalize_license(branch) for branch in branches}
        selected = {_normalize_license(token) for token in concluded.split(" AND ")}
        if not required.issubset(selected):
            errors.append("concluded expression does not satisfy every AND term")
    elif _normalize_license(concluded) != _normalize_license(declared):
        errors.append("concluded expression differs from the declared license")
    return errors


def _parse_date(value: object) -> dt.date | None:
    if not isinstance(value, str):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def validate_record(record: Mapping[str, Any], *, today: dt.date | None = None) -> list[GateIssue]:
    today = today or dt.date.today()
    subject = f"{record.get('name', '?')}=={record.get('version', '?')}"
    issues: list[GateIssue] = []

    if not isinstance(record.get("name"), str) or not record["name"].strip():
        issues.append(GateIssue("LEDGER_NAME_MISSING", subject, "artifact name is missing"))
    if not isinstance(record.get("version"), str) or not record["version"].strip():
        issues.append(GateIssue("LEDGER_VERSION_MISSING", subject, "artifact version is missing"))
    role = record.get("role")
    if role not in ALLOWED_ROLES:
        issues.append(GateIssue("LEDGER_ROLE_INVALID", subject, f"unsupported role {role!r}"))
    if not HASH_RE.match(str(record.get("sha256", ""))):
        issues.append(GateIssue("LEDGER_HASH_INVALID", subject, "sha256 must be 64 lowercase hex characters"))
    if record.get("osi_approved") is not True:
        issues.append(GateIssue("LICENSE_NOT_OSI", subject, "artifact is not marked OSI-approved"))
    for field in ("source_url", "license_url", "compatibility", "obligations", "reviewer"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            issues.append(GateIssue("LEDGER_EVIDENCE_MISSING", subject, f"missing {field}"))

    for error in validate_spdx(
        str(record.get("spdx_declared", "")),
        str(record.get("spdx_concluded", "")),
        exception_reviewed=record.get("exception_reviewed") is True,
    ):
        issues.append(GateIssue("LICENSE_EXPRESSION_INVALID", subject, error))

    maintenance = record.get("maintenance")
    if not isinstance(maintenance, dict):
        issues.append(GateIssue("MAINTENANCE_EVIDENCE_MISSING", subject, "maintenance evidence is absent"))
    else:
        if maintenance.get("status") not in {"active", "maintained"}:
            issues.append(GateIssue("MAINTENANCE_EVIDENCE_MISSING", subject, "maintenance status is not active"))
        reviewed = _parse_date(maintenance.get("reviewed"))
        if reviewed is None:
            issues.append(GateIssue("MAINTENANCE_EVIDENCE_MISSING", subject, "maintenance review date is absent"))
        elif (today - reviewed).days > 365:
            issues.append(
                GateIssue("MAINTENANCE_EVIDENCE_EXPIRED", subject, "maintenance review is older than 365 days")
            )
        expires = _parse_date(maintenance.get("expires_at"))
        if expires is not None and expires < today:
            issues.append(GateIssue("MAINTENANCE_EVIDENCE_EXPIRED", subject, "maintenance evidence has expired"))

    for component in record.get("bundled", []):
        if not isinstance(component, dict):
            issues.append(GateIssue("BUNDLED_COMPONENT_INVALID", subject, "bundled component record is not an object"))
            continue
        if component.get("spdx") in BLOCKED_LICENSES or not isinstance(component.get("spdx"), str):
            issues.append(
                GateIssue("BUNDLED_COMPONENT_UNREVIEWED", subject, "bundled component has no reviewed SPDX term")
            )
        if not component.get("evidence"):
            issues.append(
                GateIssue("BUNDLED_COMPONENT_UNREVIEWED", subject, "bundled component has no license evidence")
            )
    return issues


def _metadata_from_wheel(path: Path) -> tuple[str, str, list[str], str]:
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.count("/") == 1 and name.endswith(".dist-info/METADATA")]
        if len(names) != 1:
            raise ValueError("wheel must contain exactly one METADATA file")
        raw = archive.read(names[0])
    message = email.parser.BytesParser().parsebytes(raw)
    requires = list(message.get_all("Requires-Dist", []))
    declared = message.get("License-Expression") or ""
    if not declared:
        declared = message.get("License") or ""
        if not declared or declared.upper() == "UNKNOWN":
            classifiers = [item for item in message.get_all("Classifier", []) if item.startswith("License ::")]
            declared = CLASSIFIER_LICENSE_MAP.get(
                classifiers[0].split("::")[-1].strip(),
                "" if not classifiers else classifiers[0].split("::")[-1].strip(),
            )
    return message.get("Name", ""), message.get("Version", ""), requires, declared


def _requirement_name(requirement: str) -> str:
    base = requirement.split(";", 1)[0].strip()
    match = re.match(r"^([A-Za-z0-9_.-]+)", base)
    return normalize_name(match.group(1)) if match else ""


def _marker_applies(marker: str) -> bool:
    if not marker.strip():
        return True
    low = marker.lower().replace('"', "").replace("'", "")
    if "extra ==" in low or "extra =" in low:
        return False
    if "win32" in low or "os_name == nt" in low or "sys_platform == win32" in low:
        return False
    if "macos" in low or "darwin" in low:
        return False
    if "python_version < 3.11" in low or "python_full_version < 3.11" in low:
        return False
    if "python_version < 3.10.2" in low or "python_full_version < 3.10.2" in low:
        return False
    return "python_version >= 3.15" not in low


def required_closure(requires: Iterable[str]) -> set[str]:
    result: set[str] = set()
    for requirement in requires:
        base, _, marker = requirement.partition(";")
        if not _marker_applies(marker):
            continue
        name = _requirement_name(base)
        if name:
            result.add(name)
    return result


def _wheel_matches_platform(filename: str, platform: Mapping[str, Any]) -> bool:
    lower = filename.lower()
    arch = str(platform.get("architecture", "")).lower()
    python_minor = str(platform.get("python_minor", "")).replace(".", "")
    if "win_" in lower or "macosx" in lower:
        return False
    if arch == "x86_64" and ("aarch64" in lower or "arm64" in lower or "i686" in lower):
        return False
    if arch == "aarch64" and ("x86_64" in lower or "amd64" in lower or "i686" in lower):
        return False
    return any(tag in lower for tag in (f"cp{python_minor}", "abi3", "py3", "py2.py3"))


def _find_wheel(wheelhouse: Path, record: Mapping[str, Any]) -> Path | None:
    filename = record.get("filename")
    if isinstance(filename, str) and filename:
        candidate = wheelhouse / filename
        if candidate.is_file():
            return candidate
    pattern = f"{record.get('name', '')}-{record.get('version', '')}-*.whl"
    matches = sorted(wheelhouse.glob(pattern))
    return matches[0] if len(matches) == 1 else None


def _bootstrap_dir() -> Path | None:
    try:
        import ensurepip
    except ImportError:
        return None
    directory = Path(ensurepip.__file__).parent / "_bundled"
    return directory if directory.is_dir() else None


def check_artifacts(
    platform_key: str,
    platforms: Mapping[str, Any],
    lock: Mapping[str, LockEntry],
    ledger: Mapping[str, Any],
    wheelhouse: Path,
    *,
    bootstrap_dir: Path | None = None,
    today: dt.date | None = None,
) -> list[GateIssue]:
    issues: list[GateIssue] = []
    entry = platforms.get("platforms", {}).get(platform_key)
    if not isinstance(entry, dict):
        return [GateIssue("PLATFORM_UNKNOWN", platform_key, "platform is not present in platforms.json")]
    if ledger.get("platform") != platform_key:
        issues.append(GateIssue("PLATFORM_MISMATCH", platform_key, "license ledger targets a different platform"))
    records = {
        normalize_name(str(item.get("name", ""))): item
        for item in ledger.get("artifacts", [])
        if isinstance(item, dict)
    }
    missing = sorted(set(lock) - set(records))
    extra = sorted(set(records) - set(lock))
    for name in missing:
        issues.append(GateIssue("LEDGER_RECORD_MISSING", name, "locked artifact has no reviewed license record"))
    for name in extra:
        issues.append(GateIssue("LEDGER_RECORD_UNLOCKED", name, "license record is not part of the lock closure"))

    bootstrap = bootstrap_dir if bootstrap_dir is not None else _bootstrap_dir()
    for name, lock_entry in sorted(lock.items()):
        record = records.get(name)
        if record is None:
            continue
        issues.extend(validate_record(record, today=today))
        if str(record.get("version")) != lock_entry.version:
            issues.append(GateIssue("VERSION_MISMATCH", name, "lock and ledger versions differ"))
        if str(record.get("sha256")) != lock_entry.sha256:
            issues.append(GateIssue("HASH_MISMATCH", name, "lock and ledger hashes differ"))

        if record.get("role") == "bootstrap":
            if bootstrap is None:
                issues.append(
                    GateIssue("BOOTSTRAP_EVIDENCE_MISSING", name, "ensurepip bundle directory is unavailable")
                )
                continue
            wheel = bootstrap / str(record.get("filename", ""))
            if not wheel.is_file():
                issues.append(GateIssue("BOOTSTRAP_EVIDENCE_MISSING", name, "reviewed bootstrap wheel is absent"))
                continue
            if hashlib.sha256(wheel.read_bytes()).hexdigest() != lock_entry.sha256:
                issues.append(GateIssue("HASH_MISMATCH", name, "bootstrap wheel hash differs from the lock"))
            continue

        wheel = _find_wheel(wheelhouse, record)
        if wheel is None:
            issues.append(GateIssue("ARTIFACT_MISSING", name, "selected wheel is missing or ambiguous"))
            continue
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        if digest != lock_entry.sha256:
            issues.append(GateIssue("HASH_MISMATCH", name, "wheel hash differs from the lock"))
        if not _wheel_matches_platform(wheel.name, entry):
            issues.append(GateIssue("PLATFORM_MISMATCH", name, f"wheel {wheel.name} does not match {platform_key}"))
        try:
            meta_name, meta_version, requires, declared = _metadata_from_wheel(wheel)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            issues.append(GateIssue("ARTIFACT_INVALID", name, f"wheel metadata is unreadable: {type(exc).__name__}"))
            continue
        if normalize_name(meta_name) != name or meta_version != lock_entry.version:
            issues.append(GateIssue("ARTIFACT_INVALID", name, "wheel metadata does not match the lock"))
        for dependency in sorted(required_closure(requires)):
            if dependency not in lock:
                issues.append(GateIssue("CLOSURE_INCOMPLETE", name, f"unreviewed transitive dependency {dependency}"))
        if declared:
            declared_norm = _normalize_license(declared)
            ledger_declared = _normalize_license(str(record.get("spdx_declared", "")))
            ledger_concluded = _normalize_license(str(record.get("spdx_concluded", "")))
            branches = {_normalize_license(branch) for branch in split_expression(declared_norm)}
            if declared_norm not in {ledger_declared, ledger_concluded} and ledger_concluded not in branches:
                issues.append(
                    GateIssue("LICENSE_METADATA_DRIFT", name, "wheel license metadata differs from the ledger")
                )

    if bootstrap is not None:
        reviewed = {str(record.get("filename")) for record in records.values() if record.get("role") == "bootstrap"}
        for wheel in sorted(bootstrap.glob("*.whl")):
            if wheel.name not in reviewed:
                issues.append(GateIssue("BOOTSTRAP_UNREVIEWED", wheel.name, "bootstrap wheel has no reviewed record"))
    return issues


def check_native_links(links: Iterable[str], approved: Iterable[str]) -> list[str]:
    allowed = SYSTEM_NATIVE_LIBS | set(approved)
    return sorted({link for link in links if link not in allowed})


def native_links_for(path: Path) -> list[str]:
    try:
        completed = subprocess.run(
            ["readelf", "-d", str(path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    links: list[str] = []
    for line in completed.stdout.splitlines():
        match = re.search(r"\(NEEDED\).*\[(?P<lib>[^\]]+)\]", line)
        if match:
            links.append(match.group("lib"))
    return sorted(set(links))


def check_installed(
    platform_key: str,
    platforms: Mapping[str, Any],
    lock: Mapping[str, LockEntry],
    ledger: Mapping[str, Any],
    *,
    today: dt.date | None = None,
) -> list[GateIssue]:
    issues: list[GateIssue] = []
    if platform_key not in platforms.get("platforms", {}):
        return [GateIssue("PLATFORM_UNKNOWN", platform_key, "platform is not present in platforms.json")]
    records = {
        normalize_name(str(item.get("name", ""))): item
        for item in ledger.get("artifacts", [])
        if isinstance(item, dict)
    }
    installed: dict[str, importlib.metadata.Distribution] = {
        normalize_name(dist.metadata["Name"]): dist for dist in importlib.metadata.distributions()
    }
    project = {"knot-base"}
    for name, record in sorted(records.items()):
        if record.get("role") == "platform":
            continue
        if name not in installed:
            issues.append(GateIssue("INSTALLED_MISSING", name, "approved artifact is not installed"))
            continue
        version = installed[name].version
        if version != str(record.get("version")):
            issues.append(GateIssue("INSTALLED_DRIFT", name, "installed version differs from the approved record"))
        installed_requires = required_closure(str(item) for item in (installed[name].requires or ()))
        approved_requires = required_closure(str(item) for item in record.get("requires", ()))
        if installed_requires != approved_requires:
            issues.append(
                GateIssue("INSTALLED_DRIFT", name, "installed dependency closure differs from the approved record")
            )
        approved_links = record.get("native_links", [])
        for file in installed[name].files or []:
            if str(file).endswith(".so"):
                location = Path(installed[name].locate_file(file))
                unknown = check_native_links(native_links_for(location), approved_links)
                for link in unknown:
                    issues.append(GateIssue("NATIVE_LINK_UNREVIEWED", name, f"unreviewed native link {link}"))
    for name in sorted(set(installed) - set(records) - project):
        issues.append(GateIssue("INSTALLED_EXTRA", name, "installed distribution is outside the approved closure"))
    for name in sorted(set(lock) - set(records)):
        issues.append(GateIssue("LEDGER_RECORD_MISSING", name, "locked artifact has no reviewed record"))
    return issues


def _created_timestamp(epoch: int) -> str:
    return dt.datetime.fromtimestamp(epoch, tz=dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_sbom(ledger: Mapping[str, Any], platform_key: str, epoch: int) -> dict[str, Any]:
    packages: list[dict[str, Any]] = []
    relationships: list[dict[str, str]] = []
    artifacts = sorted(
        (item for item in ledger.get("artifacts", []) if isinstance(item, dict)),
        key=lambda item: (normalize_name(str(item.get("name", ""))), str(item.get("version", ""))),
    )
    identity = hashlib.sha256(
        json.dumps(
            [(item.get("name"), item.get("version"), item.get("sha256")) for item in artifacts],
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    for item in artifacts:
        safe = re.sub(r"[^A-Za-z0-9.-]", "-", normalize_name(str(item.get("name", ""))))
        spdx_id = f"SPDXRef-Package-{safe}-{item.get('version')}"
        packages.append(
            {
                "SPDXID": spdx_id,
                "name": str(item.get("name")),
                "versionInfo": str(item.get("version")),
                "downloadLocation": "NOASSERTION",
                "filesAnalyzed": False,
                "licenseConcluded": str(item.get("spdx_concluded")),
                "licenseDeclared": str(item.get("spdx_declared")),
                "copyrightText": "NOASSERTION",
                "supplier": "NOASSERTION",
                "comment": f"role={item.get('role')}; sha256={item.get('sha256')}",
            }
        )
        relationships.append(
            {
                "spdxElementId": "SPDXRef-DOCUMENT",
                "relationshipType": "DESCRIBES",
                "relatedSpdxElement": spdx_id,
            }
        )
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"knot-base-dependencies-{platform_key}",
        "documentNamespace": f"https://knot-base.invalid/spdx/dependencies/{identity}",
        "creationInfo": {
            "created": _created_timestamp(epoch),
            "creators": ["Tool: knot-base-check-dependencies"],
        },
        "packages": packages,
        "relationships": relationships,
    }


def _load_context(root: Path, platform_key: str) -> tuple[dict[str, Any], dict[str, LockEntry], dict[str, Any]]:
    platforms = load_json(root / "requirements" / "platforms.json")
    entry = platforms.get("platforms", {}).get(platform_key)
    if not isinstance(entry, dict):
        raise ValueError(f"unknown platform {platform_key}")
    lock = parse_lock((root / str(entry["lock"])).read_text(encoding="utf-8"))
    ledger = load_json(root / str(entry["license_ledger"]))
    return platforms, lock, ledger


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Knot Base fail-closed dependency gate")
    parser.add_argument("--phase", choices=("artifacts", "installed"), required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--wheelhouse", type=Path, default=None)
    parser.add_argument("--sbom", type=Path, default=None)
    parser.add_argument("--bootstrap-dir", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)

    try:
        platforms, lock, ledger = _load_context(args.root, args.platform)
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR [GATE_CONFIG] {type(exc).__name__}: cannot load gate configuration", file=sys.stderr)
        return 1

    if args.phase == "artifacts":
        if args.wheelhouse is None:
            print("ERROR [GATE_CONFIG] --wheelhouse is required for the artifacts phase", file=sys.stderr)
            return 1
        issues = check_artifacts(
            args.platform,
            platforms,
            lock,
            ledger,
            args.wheelhouse,
            bootstrap_dir=args.bootstrap_dir,
        )
    else:
        issues = check_installed(args.platform, platforms, lock, ledger)
        if not issues and args.sbom is not None:
            epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "315532800"))
            document = build_sbom(ledger, args.platform, epoch)
            args.sbom.parent.mkdir(parents=True, exist_ok=True)
            args.sbom.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for issue in issues:
        print(issue.format(), file=sys.stderr)
    if issues:
        print(f"FAIL [dependencies] {len(issues)} issue(s) for {args.platform}", file=sys.stderr)
        return 1
    print(f"OK [dependencies] {args.phase} closure verified for {args.platform}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
