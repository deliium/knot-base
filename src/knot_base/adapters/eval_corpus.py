"""Guarded loading of admitted synthetic evaluation corpora.

The adapter is read-only, binds every listed file to its manifest hash and keeps the
judgment projection separate from the public one. It never writes, never creates XDG
state and never exposes an absolute path to a worker.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from knot_base.domain.evaluation import (
    JUDGMENT_ROLES,
    MAX_CORPUS_FILE_BYTES,
    MAX_CORPUS_TOTAL_BYTES,
    META_ROLES,
    PUBLIC_ROLES,
    CorpusFile,
    CorpusManifest,
    JudgmentV1,
    QueryV1,
    VerifiedCorpus,
    parse_judgments,
    parse_manifest,
    parse_queries,
    sha256_hex,
    subset_digest,
)
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.limits import MAX_MANIFEST_JSON_BYTES
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.runtime.paths import XdgPaths, check_isolated, identify_vault, validate_app_dirs
from knot_base.runtime.safe_read import read_regular

_MANIFEST_NAME = "manifest.json"
_FORBIDDEN_SUFFIXES = frozenset({".gz", ".zip", ".xz", ".bz2", ".exe", ".so", ".pyc", ".whl"})
_EXECUTABLE_MAGIC = (b"\x7fELF", b"MZ")


def _looks_executable(payload: bytes) -> bool:
    return any(payload.startswith(magic) for magic in _EXECUTABLE_MAGIC)


def _read_manifest(root_fd: int) -> Result[tuple[bytes, CorpusManifest]]:
    payload = read_regular(root_fd, VaultRelativePath(_MANIFEST_NAME), limit=MAX_MANIFEST_JSON_BYTES)
    if not isinstance(payload, Ok):
        return payload
    try:
        decoded = json.loads(payload.value.decode("utf-8"))
        manifest = parse_manifest(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return err("INVALID_ARGUMENT")
    return ok((payload.value, manifest))


def _read_entry(root_fd: int, relative_path: str, role: str, subset: str, sha256: str) -> Result[CorpusFile]:
    candidate = Path(relative_path)
    if candidate.suffix.lower() in _FORBIDDEN_SUFFIXES:
        return err("POLICY_DENIED")
    try:
        path = VaultRelativePath(relative_path)
    except ValueError:
        return err("UNSAFE_PATH")
    payload = read_regular(root_fd, path, limit=MAX_CORPUS_FILE_BYTES)
    if not isinstance(payload, Ok):
        return payload
    if _looks_executable(payload.value):
        return err("POLICY_DENIED")
    if sha256_hex(payload.value) != sha256:
        return err("STALE_REVISION")
    try:
        return ok(CorpusFile(role=role, relative_path=relative_path, subset=subset, sha256=sha256, data=payload.value))
    except ValueError:
        return err("INVALID_ARGUMENT")


def load_corpus(
    corpus_id: str,
    bundle_root: Path,
    subset: str,
    *,
    expected_manifest_sha256: str | None = None,
) -> Result[VerifiedCorpus]:
    """Load and verify one admitted subset; never decode scoring labels here."""

    if not isinstance(corpus_id, str) or not corpus_id or not isinstance(subset, str) or not subset:
        return err("INVALID_ARGUMENT")
    identity = identify_vault(bundle_root)
    if not isinstance(identity, Ok):
        return identity
    try:
        root_fd = os.open(identity.value.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return err("UNSAFE_PATH")
    try:
        manifest_result = _read_manifest(root_fd)
        if not isinstance(manifest_result, Ok):
            return manifest_result
        raw_manifest, manifest = manifest_result.value
        manifest_sha256 = sha256_hex(raw_manifest)
        if expected_manifest_sha256 is not None and manifest_sha256 != expected_manifest_sha256:
            return err("STALE_REVISION")
        if manifest.corpus_id != corpus_id:
            return err("INVALID_ARGUMENT")
        if subset not in manifest.subsets:
            return err("NOT_FOUND")

        public_files: list[CorpusFile] = []
        judgment_files: list[CorpusFile] = []
        total = 0
        for entry in manifest.entries_for(subset, PUBLIC_ROLES | JUDGMENT_ROLES):
            loaded = _read_entry(root_fd, entry.relative_path, entry.role, entry.subset, entry.sha256)
            if not isinstance(loaded, Ok):
                return loaded
            total += len(loaded.value.data)
            if total > MAX_CORPUS_TOTAL_BYTES:
                return err("INVALID_ARGUMENT")
            if entry.role in PUBLIC_ROLES:
                public_files.append(loaded.value)
            else:
                judgment_files.append(loaded.value)
        for entry in manifest.entries_for("all", META_ROLES):
            loaded_meta = _read_entry(root_fd, entry.relative_path, entry.role, entry.subset, entry.sha256)
            if not isinstance(loaded_meta, Ok):
                return loaded_meta

        expected_public = subset_digest(manifest, subset, PUBLIC_ROLES)
        expected_judgment = subset_digest(manifest, subset, JUDGMENT_ROLES)
        spec = manifest.subsets[subset]
        if expected_public != spec.public_sha256 or expected_judgment != spec.judgment_sha256:
            return err("STALE_REVISION")

        recheck = _read_manifest(root_fd)
        if not isinstance(recheck, Ok) or sha256_hex(recheck.value[0]) != manifest_sha256:
            return err("STALE_REVISION")

        return ok(
            VerifiedCorpus(
                corpus_id=manifest.corpus_id,
                revision=manifest.revision,
                subset=subset,
                manifest_sha256=manifest_sha256,
                public_sha256=expected_public,
                judgment_sha256=expected_judgment,
                public_files=tuple(public_files),
                judgment_files=tuple(judgment_files),
            )
        )
    finally:
        os.close(root_fd)


def _files_for_role(verified: VerifiedCorpus, role: str) -> tuple[CorpusFile, ...]:
    selected = [item for item in (*verified.public_files, *verified.judgment_files) if item.role == role]
    return tuple(sorted(selected, key=lambda item: item.relative_path))


def load_queries(verified: VerifiedCorpus) -> Result[tuple[QueryV1, ...]]:
    queries: list[QueryV1] = []
    for item in _files_for_role(verified, "query"):
        try:
            decoded = json.loads(item.data.decode("utf-8"))
            parsed = parse_queries(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return err("INVALID_ARGUMENT")
        queries.extend(parsed)
    if not queries:
        return err("NOT_FOUND")
    ids = [query.query_id for query in queries]
    if len(set(ids)) != len(ids):
        return err("INVALID_ARGUMENT")
    return ok(tuple(queries))


def _note_index(verified: VerifiedCorpus) -> dict[str, tuple[str, bytes]]:
    notes: dict[str, tuple[str, bytes]] = {}
    for item in verified.public_files:
        if item.role != "vault" or not item.relative_path.endswith(".md"):
            continue
        parsed = parse_frontmatter(item.data)
        for entry in parsed.frontmatter.entries:
            if entry.key != "id" or entry.kind != "scalar":
                continue
            note_id = str(entry.scalar).strip()
            if note_id:
                notes[note_id] = (item.relative_path, item.data)
    return notes


def _splits_utf8(raw: bytes, start: int, end: int) -> bool:
    return any(0 < offset < len(raw) and raw[offset] & 0xC0 == 0x80 for offset in (start, end))


def _validate_judgment_sources(verified: VerifiedCorpus, judgments: tuple[JudgmentV1, ...]) -> str | None:
    notes = _note_index(verified)
    public_paths = {item.relative_path: item.data for item in verified.public_files}
    for judgment in judgments:
        for group in judgment.evidence_groups:
            for alternative in group.alternatives:
                target = notes.get(alternative.note_id)
                if target is None:
                    return "IDENTITY_CONFLICT"
                note_path, raw = target
                if alternative.content_hash != sha256_hex(raw):
                    return "STALE_REVISION"
                if alternative.source_namespace not in {"note", "source"}:
                    return "INVALID_ARGUMENT"
                if alternative.source_namespace == "note" and alternative.source_id != note_path:
                    return "INVALID_ARGUMENT"
                if alternative.source_namespace == "source":
                    payload = public_paths.get(alternative.source_id)
                    if payload is None or sha256_hex(payload) != alternative.content_hash:
                        return "STALE_REVISION"
                    raw = payload
                if alternative.end_byte > len(raw):
                    return "INVALID_ARGUMENT"
                if _splits_utf8(raw, alternative.start_byte, alternative.end_byte):
                    return "INVALID_ARGUMENT"
        for path in judgment.relation_paths:
            if any(endpoint not in notes for endpoint in path.endpoints):
                return "IDENTITY_CONFLICT"
    return None


def load_judgments(verified: VerifiedCorpus) -> Result[tuple[JudgmentV1, ...]]:
    """Decode the verified label bytes only after worker traces are fixed."""

    judgments: list[JudgmentV1] = []
    for item in _files_for_role(verified, "judgment"):
        try:
            decoded = json.loads(item.data.decode("utf-8"))
            parsed = parse_judgments(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return err("INVALID_ARGUMENT")
        judgments.extend(parsed)
    if not judgments:
        return err("NOT_FOUND")
    queries = load_queries(verified)
    if not isinstance(queries, Ok):
        return queries
    known = {query.query_id for query in queries.value}
    if any(judgment.query_id not in known for judgment in judgments):
        return err("INVALID_ARGUMENT")
    ids = [judgment.query_id for judgment in judgments]
    if len(set(ids)) != len(ids):
        return err("INVALID_ARGUMENT")
    problem = _validate_judgment_sources(verified, tuple(judgments))
    if problem is not None:
        return err(problem)
    return ok(tuple(judgments))


def check_bundle_isolation(paths: XdgPaths, bundle_root: Path) -> Result[None]:
    """Refuse a bundle that equals, contains or is contained by a writable app root."""

    validated = validate_app_dirs(paths)
    if not isinstance(validated, Ok):
        return validated
    return check_isolated(paths, bundle_root)


__all__ = [
    "check_bundle_isolation",
    "load_corpus",
    "load_judgments",
    "load_queries",
]
