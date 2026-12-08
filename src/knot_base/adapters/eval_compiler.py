"""Read-only loader for independently labelled compiler evaluation cases."""

from __future__ import annotations

import json
import re

from knot_base.domain.evaluation import (
    CompilerJudgmentV1,
    CompilerObservationV1,
    ObservedElement,
    ProtectedLiteral,
    RequiredSlice,
    VerifiedCorpus,
    sha256_hex,
)
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.results import Result, err, ok

_ASSET_REF = re.compile(r"!\[\[([^\]|#]+)")


def _note_bytes(verified: VerifiedCorpus) -> dict[str, bytes]:
    return {item.relative_path: item.data for item in verified.public_files if item.role == "vault"}


def _span(raw: bytes, needle: bytes) -> tuple[int, int] | None:
    start = raw.find(needle)
    if start < 0:
        return None
    return start, start + len(needle)


def _line_span(raw: bytes, predicate: object) -> tuple[int, int] | None:
    starts: list[int] = []
    ends: list[int] = []
    offset = 0
    for line in raw.splitlines(keepends=True):
        text = line.rstrip(b"\r\n")
        if callable(predicate) and predicate(text):
            if not starts:
                starts.append(offset)
            ends.append(offset + len(line))
        elif starts and ends:
            break
        offset += len(line)
    if not starts or not ends:
        return None
    return starts[0], ends[-1]


def _block_span(raw: bytes, opener: bytes, closer: bytes) -> tuple[int, int] | None:
    start = raw.find(opener)
    if start < 0:
        return None
    end = raw.find(closer, start + len(opener))
    if end < 0:
        return None
    return start, end + len(closer)


def _inline_math_span(raw: bytes) -> tuple[int, int] | None:
    start = raw.find(b"$")
    if start < 0 or raw.find(b"$", start + 1) < 0:
        return None
    end = raw.find(b"$", start + 1)
    return start, end + 1


def _required_slices(note_id: str, raw: bytes, literals: tuple[str, ...]) -> tuple[RequiredSlice, ...]:
    slices: list[RequiredSlice] = []

    def add(kind: str, span: tuple[int, int] | None) -> None:
        if span is None:
            return
        start, end = span
        slices.append(
            RequiredSlice(
                kind=kind,
                note_id=note_id,
                content_sha256=sha256_hex(raw[start:end]),
                start_byte=start,
                end_byte=end,
            )
        )

    add("table", _line_span(raw, lambda line: line.startswith(b"|")))
    add("image", _line_span(raw, lambda line: b"![[" in line))
    add("code", _block_span(raw, b"```", b"```"))
    add("formula", _block_span(raw, b"$$", b"$$") or _inline_math_span(raw))
    for literal in literals:
        add("number", _span(raw, literal.encode("utf-8")))
    return tuple(slices)


def _note_id(raw: bytes) -> str | None:
    parsed = parse_frontmatter(raw)
    for entry in parsed.frontmatter.entries:
        if entry.key == "id" and entry.kind == "scalar":
            value = str(entry.scalar).strip()
            return value or None
    return None


def build_identity_observation(
    verified: VerifiedCorpus,
    judgment: CompilerJudgmentV1,
) -> CompilerObservationV1:
    """Build a deterministic read-only identity control for one labelled case."""

    for item in verified.public_files:
        if item.role != "vault" or _note_id(item.data) != judgment.note_id:
            continue
        elements = tuple(
            ObservedElement(
                kind=required.kind,
                note_id=required.note_id,
                content_sha256=required.content_sha256,
                disposition="active",
                start_byte=required.start_byte,
                end_byte=required.end_byte,
            )
            for required in judgment.required_slices
        )
        return CompilerObservationV1(
            case_id=judgment.case_id,
            snapshot_digest=sha256_hex(item.data),
            actions=judgment.expected_actions,
            elements=elements,
            text_by_note=((judgment.note_id, item.data),),
            assets=tuple((relative, digest, True) for relative, digest in judgment.expected_assets),
            integrated_sources=1,
        )
    raise ValueError("compiler case note is absent from the admitted corpus")


def load_compiler_judgments(verified: VerifiedCorpus) -> Result[tuple[CompilerJudgmentV1, ...]]:
    notes = _note_bytes(verified)
    asset_hashes = {item.relative_path: sha256_hex(item.data) for item in verified.public_files if item.role == "asset"}
    judgments: list[CompilerJudgmentV1] = []
    for item in verified.judgment_files:
        if item.role != "case":
            continue
        try:
            payload = json.loads(item.data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return err("INVALID_ARGUMENT")
        if not isinstance(payload, dict):
            return err("INVALID_ARGUMENT")
        relative = payload.get("relative_path")
        note_id = payload.get("note_id")
        action = payload.get("expects", {}).get("action") if isinstance(payload.get("expects"), dict) else None
        if not isinstance(relative, str) or not isinstance(note_id, str) or not isinstance(action, str):
            return err("INVALID_ARGUMENT")
        raw = notes.get(relative)
        if raw is None:
            return err("IDENTITY_CONFLICT")
        literals = tuple(
            str(value) for value in payload.get("protected_literals", []) if isinstance(value, str) and value
        )
        assets: list[tuple[str, str]] = []
        for match in _ASSET_REF.finditer(raw.decode("utf-8", errors="strict")):
            reference = match.group(1).strip()
            normalized = reference if reference.startswith("assets/") else f"assets/{reference}"
            digest = asset_hashes.get(f"vault/{relative.split('/', 2)[1]}/{normalized}")
            if digest is not None:
                assets.append((normalized, digest))
        try:
            judgments.append(
                CompilerJudgmentV1(
                    case_id=str(payload.get("case_id", "")),
                    note_id=note_id,
                    source_sha256=sha256_hex(raw),
                    expected_actions=(action,),
                    required_slices=_required_slices(note_id, raw, literals),
                    protected_literals=tuple(ProtectedLiteral(value) for value in literals),
                    expected_assets=tuple(assets),
                )
            )
        except ValueError:
            return err("INVALID_ARGUMENT")
    if not judgments:
        return err("NOT_FOUND")
    ids = [judgment.case_id for judgment in judgments]
    if len(set(ids)) != len(ids):
        return err("INVALID_ARGUMENT")
    return ok(tuple(judgments))


def build_compiler_judgment(
    *,
    case_id: str,
    note_id: str,
    raw: bytes,
    expected_actions: tuple[str, ...] = ("ENRICH",),
    protected_literals: tuple[str, ...] = (),
) -> CompilerJudgmentV1:
    """Build a judgment from a note's original bytes for ad-hoc qualification."""

    return CompilerJudgmentV1(
        case_id=case_id,
        note_id=note_id,
        source_sha256=sha256_hex(raw),
        expected_actions=expected_actions,
        required_slices=_required_slices(note_id, raw, protected_literals),
        protected_literals=tuple(ProtectedLiteral(value) for value in protected_literals),
    )


__all__ = ["build_compiler_judgment", "build_identity_observation", "load_compiler_judgments"]
