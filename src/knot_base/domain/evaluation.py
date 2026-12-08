"""Immutable evaluation records and canonical projections.

Everything here is standard-library only and has no filesystem, network or writer
capability. Public corpus inputs and sealed scoring labels are separate types so the
evaluation coordinator can project one without the other.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Literal

from knot_base.domain.identity import NoteId

EVALUATION_SCHEMA_VERSION = 1

# v1 ceilings from the v1-07 plan.
MAX_CORPUS_FILES = 1_024
MAX_CORPUS_FILE_BYTES = 8 * 1024 * 1024
MAX_CORPUS_TOTAL_BYTES = 64 * 1024 * 1024
MAX_CORPUS_QUERIES = 256

EvalRole = Literal["vault", "source", "asset", "query", "judgment", "case", "review", "rights"]
PUBLIC_ROLES: frozenset[str] = frozenset({"vault", "source", "asset", "query"})
JUDGMENT_ROLES: frozenset[str] = frozenset({"judgment", "case"})
META_ROLES: frozenset[str] = frozenset({"review", "rights"})
ALL_ROLES: frozenset[str] = PUBLIC_ROLES | JUDGMENT_ROLES | META_ROLES

ExpectedOutcome = Literal["answer", "abstain", "ambiguous"]


def canonical_json_bytes(payload: object) -> bytes:
    """Canonical JSON used for every corpus digest: UTF-8, sorted keys, no floats."""

    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _require_text(value: object, *, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be nonempty text")
    return value


def _require_mapping(value: object, *, field_name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{field_name} must be an object")
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise ValueError(f"{field_name} keys must be text")
        result[key] = item
    return result


def _require_sequence(value: object, *, field_name: str) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be an array")
    return value


def _require_int(value: object, *, field_name: str, minimum: int = 0) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ValueError(f"{field_name} must be an integer >= {minimum}")
    return value


def _require_hash(value: object, *, field_name: str) -> str:
    text = _require_text(value, field_name=field_name)
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        raise ValueError(f"{field_name} must be a lowercase sha256 digest")
    return text


@dataclass(frozen=True, slots=True)
class CorpusEntry:
    role: str
    relative_path: str
    subset: str
    size_bytes: int
    sha256: str

    def __post_init__(self) -> None:
        if self.role not in ALL_ROLES:
            raise ValueError(f"unknown corpus role: {self.role}")
        _require_text(self.relative_path, field_name="relative_path")
        _require_text(self.subset, field_name="subset")
        if self.size_bytes < 0:
            raise ValueError("size_bytes must be nonnegative")
        if self.size_bytes > MAX_CORPUS_FILE_BYTES:
            raise ValueError("corpus file exceeds the v1 per-file ceiling")
        _require_hash(self.sha256, field_name="sha256")

    def to_dict(self) -> dict[str, object]:
        return {
            "role": self.role,
            "relative_path": self.relative_path,
            "subset": self.subset,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
        }


@dataclass(frozen=True, slots=True)
class SubsetSpec:
    public_sha256: str
    judgment_sha256: str

    def __post_init__(self) -> None:
        _require_hash(self.public_sha256, field_name="public_sha256")
        _require_hash(self.judgment_sha256, field_name="judgment_sha256")

    def to_dict(self) -> dict[str, object]:
        return {"public_sha256": self.public_sha256, "judgment_sha256": self.judgment_sha256}


@dataclass(frozen=True, slots=True)
class CorpusManifest:
    schema_version: int
    corpus_id: str
    revision: str
    subsets: dict[str, SubsetSpec]
    entries: tuple[CorpusEntry, ...]

    def __post_init__(self) -> None:
        if self.schema_version != EVALUATION_SCHEMA_VERSION:
            raise ValueError("unsupported evaluation corpus schema version")
        _require_text(self.corpus_id, field_name="corpus_id")
        _require_text(self.revision, field_name="revision")
        if not self.entries:
            raise ValueError("corpus manifest requires entries")
        if len(self.entries) > MAX_CORPUS_FILES:
            raise ValueError("corpus file count exceeds the v1 ceiling")
        paths = [entry.relative_path for entry in self.entries]
        if len(set(paths)) != len(paths):
            raise ValueError("corpus relative paths must be unique")
        normalized = {path.lower() for path in paths}
        if len(normalized) != len(paths):
            raise ValueError("corpus relative paths collide after case normalization")
        for subset in self.subsets.values():
            if subset.public_sha256 == subset.judgment_sha256:
                raise ValueError("public and judgment digests must differ")
        if len(self.entries) and sum(entry.size_bytes for entry in self.entries) > MAX_CORPUS_TOTAL_BYTES:
            raise ValueError("corpus total bytes exceed the v1 ceiling")
        for entry in self.entries:
            if entry.size_bytes > MAX_CORPUS_FILE_BYTES:
                raise ValueError("corpus file exceeds the v1 per-file ceiling")

    def entries_for(self, subset: str, roles: frozenset[str]) -> tuple[CorpusEntry, ...]:
        selected = [entry for entry in self.entries if entry.subset == subset and entry.role in roles]
        return tuple(sorted(selected, key=lambda entry: entry.relative_path))


def _entry_from_dict(payload: object) -> CorpusEntry:
    mapping = _require_mapping(payload, field_name="entry")
    return CorpusEntry(
        role=_require_text(mapping.get("role"), field_name="entry.role"),
        relative_path=_require_text(mapping.get("relative_path"), field_name="entry.relative_path"),
        subset=_require_text(mapping.get("subset"), field_name="entry.subset"),
        size_bytes=_require_int(mapping.get("size_bytes"), field_name="entry.size_bytes"),
        sha256=_require_hash(mapping.get("sha256"), field_name="entry.sha256"),
    )


def parse_manifest(payload: object) -> CorpusManifest:
    mapping = _require_mapping(payload, field_name="manifest")
    subsets_raw = _require_mapping(mapping.get("subsets"), field_name="subsets")
    subsets: dict[str, SubsetSpec] = {}
    for name, spec_raw in subsets_raw.items():
        _require_text(name, field_name="subset name")
        spec = _require_mapping(spec_raw, field_name=f"subset {name}")
        subsets[name] = SubsetSpec(
            public_sha256=_require_hash(spec.get("public_sha256"), field_name=f"{name}.public_sha256"),
            judgment_sha256=_require_hash(spec.get("judgment_sha256"), field_name=f"{name}.judgment_sha256"),
        )
    entries = tuple(_entry_from_dict(item) for item in _require_sequence(mapping.get("entries"), field_name="entries"))
    return CorpusManifest(
        schema_version=_require_int(mapping.get("schema_version"), field_name="schema_version", minimum=1),
        corpus_id=_require_text(mapping.get("corpus_id"), field_name="corpus_id"),
        revision=_require_text(mapping.get("revision"), field_name="revision"),
        subsets=subsets,
        entries=entries,
    )


def subset_projection(manifest: CorpusManifest, subset: str, roles: frozenset[str]) -> bytes:
    """Canonical projection whose digest a human reviewer approves."""

    payload = {
        "corpus_id": manifest.corpus_id,
        "revision": manifest.revision,
        "subset": subset,
        "entries": [
            {
                "relative_path": entry.relative_path,
                "role": entry.role,
                "sha256": entry.sha256,
                "size_bytes": entry.size_bytes,
            }
            for entry in manifest.entries_for(subset, roles)
        ],
    }
    return canonical_json_bytes(payload) + b"\n"


def subset_digest(manifest: CorpusManifest, subset: str, roles: frozenset[str]) -> str:
    return sha256_hex(subset_projection(manifest, subset, roles))


@dataclass(frozen=True, slots=True)
class CorpusFile:
    role: str
    relative_path: str
    subset: str
    sha256: str
    data: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if self.role not in ALL_ROLES:
            raise ValueError("unknown corpus role")
        _require_hash(self.sha256, field_name="sha256")
        if sha256_hex(self.data) != self.sha256:
            raise ValueError("corpus bytes do not match the declared hash")


@dataclass(frozen=True, slots=True)
class VerifiedCorpus:
    """A manifest-verified subset. Judgment bytes are never part of the worker view."""

    corpus_id: str
    revision: str
    subset: str
    manifest_sha256: str
    public_sha256: str
    judgment_sha256: str
    public_files: tuple[CorpusFile, ...]
    judgment_files: tuple[CorpusFile, ...]

    def worker_files(self) -> tuple[CorpusFile, ...]:
        return self.public_files

    def public_bytes_by_path(self) -> dict[str, bytes]:
        return {item.relative_path: item.data for item in self.public_files}

    def judgment_bytes_by_path(self) -> dict[str, bytes]:
        return {item.relative_path: item.data for item in self.judgment_files}


@dataclass(frozen=True, slots=True)
class QueryV1:
    query_id: str
    text: str
    language: str
    subset: str
    tags: tuple[str, ...]
    family_id: str

    def __post_init__(self) -> None:
        _require_text(self.query_id, field_name="query_id")
        _require_text(self.text, field_name="query text")
        _require_text(self.language, field_name="language")
        _require_text(self.subset, field_name="subset")
        _require_text(self.family_id, field_name="family_id")
        if len(self.tags) > 32:
            raise ValueError("too many query tags")

    def worker_view(self) -> dict[str, str]:
        return {"query_id": self.query_id, "text": self.text}


def parse_queries(payload: object) -> tuple[QueryV1, ...]:
    mapping = _require_mapping(payload, field_name="queries document")
    if _require_int(mapping.get("schema_version"), field_name="schema_version", minimum=1) != (
        EVALUATION_SCHEMA_VERSION
    ):
        raise ValueError("unsupported query schema version")
    queries: list[QueryV1] = []
    for index, raw in enumerate(_require_sequence(mapping.get("queries"), field_name="queries")):
        item = _require_mapping(raw, field_name=f"queries[{index}]")
        tags_raw = _require_sequence(item.get("tags", []), field_name=f"queries[{index}].tags")
        tags = tuple(_require_text(tag, field_name="query tag") for tag in tags_raw)
        queries.append(
            QueryV1(
                query_id=_require_text(item.get("query_id"), field_name="query_id"),
                text=_require_text(item.get("text"), field_name="text"),
                language=_require_text(item.get("language"), field_name="language"),
                subset=_require_text(item.get("subset"), field_name="subset"),
                tags=tags,
                family_id=_require_text(item.get("family_id"), field_name="family_id"),
            )
        )
    if len(queries) > MAX_CORPUS_QUERIES:
        raise ValueError("query count exceeds the v1 ceiling")
    ids = [query.query_id for query in queries]
    if len(set(ids)) != len(ids):
        raise ValueError("query IDs must be unique")
    return tuple(queries)


@dataclass(frozen=True, slots=True)
class AnswerAtom:
    value: str
    unit: str = ""
    version: str = ""

    def __post_init__(self) -> None:
        _require_text(self.value, field_name="answer atom value")
        if "\x00" in self.value or "\x00" in self.unit or "\x00" in self.version:
            raise ValueError("answer atoms must not contain NUL")


@dataclass(frozen=True, slots=True)
class EvidenceAlternative:
    note_id: str
    source_namespace: str
    source_id: str
    content_hash: str
    start_byte: int
    end_byte: int
    grade: int

    def __post_init__(self) -> None:
        _require_text(self.note_id, field_name="evidence note_id")
        try:
            NoteId.parse(self.note_id)
        except ValueError as exc:
            raise ValueError("evidence note_id must be a canonical lowercase UUIDv4") from exc
        _require_text(self.source_namespace, field_name="evidence source namespace")
        _require_text(self.source_id, field_name="evidence source id")
        _require_hash(self.content_hash, field_name="evidence content hash")
        if self.start_byte < 0 or self.end_byte <= self.start_byte:
            raise ValueError("evidence span must be a nonempty forward range")
        if self.grade not in {1, 2}:
            raise ValueError("evidence grade must be 1 or 2")

    def to_dict(self) -> dict[str, object]:
        return {
            "note_id": self.note_id,
            "source_namespace": self.source_namespace,
            "source_id": self.source_id,
            "content_hash": self.content_hash,
            "start_byte": self.start_byte,
            "end_byte": self.end_byte,
            "grade": self.grade,
        }


@dataclass(frozen=True, slots=True)
class EvidenceGroup:
    alternatives: tuple[EvidenceAlternative, ...]

    def __post_init__(self) -> None:
        if not self.alternatives:
            raise ValueError("evidence group requires at least one alternative")


@dataclass(frozen=True, slots=True)
class RelationPath:
    relation_ids: tuple[str, ...]
    endpoints: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.relation_ids:
            raise ValueError("relation path requires at least one relation")
        if len(self.endpoints) != len(self.relation_ids) + 1:
            raise ValueError("relation path endpoints must bracket every relation")
        for value in (*self.relation_ids, *self.endpoints):
            _require_text(value, field_name="relation path component")
        for endpoint in self.endpoints:
            try:
                NoteId.parse(endpoint)
            except ValueError as exc:
                raise ValueError("relation path endpoints must be canonical lowercase UUIDv4 values") from exc


@dataclass(frozen=True, slots=True)
class ReviewRecord:
    author: str
    checker: str
    method: str
    date: str
    input_sha256: str
    label_sha256: str

    def __post_init__(self) -> None:
        for value in (self.author, self.checker, self.method, self.date):
            _require_text(value, field_name="review record field")
        _require_hash(self.input_sha256, field_name="review input digest")
        _require_hash(self.label_sha256, field_name="review label digest")


@dataclass(frozen=True, slots=True)
class JudgmentV1:
    query_id: str
    expected: ExpectedOutcome
    atoms: tuple[AnswerAtom, ...]
    evidence_groups: tuple[EvidenceGroup, ...]
    relation_paths: tuple[RelationPath, ...]
    reason: str = ""
    compiler_cases: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.query_id, field_name="judgment query_id")
        if self.expected not in {"answer", "abstain", "ambiguous"}:
            raise ValueError("judgment expected outcome is unsupported")
        if self.expected == "ambiguous" and not self.reason:
            raise ValueError("ambiguous judgments require a reason")
        if self.expected == "answer" and not self.evidence_groups:
            raise ValueError("answer judgments require at least one evidence group")
        if self.expected == "abstain" and self.evidence_groups:
            raise ValueError("abstention judgments must not carry positive evidence")
        if len(self.compiler_cases) > 64:
            raise ValueError("too many compiler case keys")


def _parse_atom(payload: object) -> AnswerAtom:
    if isinstance(payload, str):
        return AnswerAtom(payload)
    mapping = _require_mapping(payload, field_name="answer atom")
    return AnswerAtom(
        value=_require_text(mapping.get("value"), field_name="atom.value"),
        unit=str(mapping.get("unit", "")),
        version=str(mapping.get("version", "")),
    )


def _parse_alternative(payload: object) -> EvidenceAlternative:
    mapping = _require_mapping(payload, field_name="evidence alternative")
    return EvidenceAlternative(
        note_id=_require_text(mapping.get("note_id"), field_name="note_id"),
        source_namespace=_require_text(mapping.get("source_namespace"), field_name="source_namespace"),
        source_id=_require_text(mapping.get("source_id"), field_name="source_id"),
        content_hash=_require_hash(mapping.get("content_hash"), field_name="content_hash"),
        start_byte=_require_int(mapping.get("start_byte"), field_name="start_byte"),
        end_byte=_require_int(mapping.get("end_byte"), field_name="end_byte"),
        grade=_require_int(mapping.get("grade"), field_name="grade", minimum=1),
    )


def parse_judgments(payload: object) -> tuple[JudgmentV1, ...]:
    mapping = _require_mapping(payload, field_name="judgments document")
    if _require_int(mapping.get("schema_version"), field_name="schema_version", minimum=1) != (
        EVALUATION_SCHEMA_VERSION
    ):
        raise ValueError("unsupported judgment schema version")
    judgments: list[JudgmentV1] = []
    for index, raw in enumerate(_require_sequence(mapping.get("judgments"), field_name="judgments")):
        item = _require_mapping(raw, field_name=f"judgments[{index}]")
        atoms = tuple(_parse_atom(atom) for atom in _require_sequence(item.get("atoms", []), field_name="atoms"))
        groups: list[EvidenceGroup] = []
        for group_raw in _require_sequence(item.get("evidence_groups", []), field_name="evidence_groups"):
            group_mapping = _require_mapping(group_raw, field_name="evidence group")
            alternatives = tuple(
                _parse_alternative(alternative)
                for alternative in _require_sequence(
                    group_mapping.get("alternatives"), field_name="evidence alternatives"
                )
            )
            groups.append(EvidenceGroup(alternatives))
        paths: list[RelationPath] = []
        for path_raw in _require_sequence(item.get("relation_paths", []), field_name="relation_paths"):
            path_mapping = _require_mapping(path_raw, field_name="relation path")
            paths.append(
                RelationPath(
                    relation_ids=tuple(
                        _require_text(value, field_name="relation id")
                        for value in _require_sequence(path_mapping.get("relation_ids"), field_name="relation_ids")
                    ),
                    endpoints=tuple(
                        _require_text(value, field_name="endpoint")
                        for value in _require_sequence(path_mapping.get("endpoints"), field_name="endpoints")
                    ),
                )
            )
        judgments.append(
            JudgmentV1(
                query_id=_require_text(item.get("query_id"), field_name="query_id"),
                expected=_require_text(item.get("expected"), field_name="expected"),  # type: ignore[arg-type]
                atoms=atoms,
                evidence_groups=tuple(groups),
                relation_paths=tuple(paths),
                reason=str(item.get("reason", "")),
                compiler_cases=tuple(
                    _require_text(value, field_name="compiler case")
                    for value in _require_sequence(item.get("compiler_cases", []), field_name="compiler_cases")
                ),
            )
        )
    ids = [judgment.query_id for judgment in judgments]
    if len(set(ids)) != len(ids):
        raise ValueError("judgment query IDs must be unique")
    return tuple(judgments)


def parse_review(payload: object) -> ReviewRecord:
    mapping = _require_mapping(payload, field_name="review record")
    return ReviewRecord(
        author=_require_text(mapping.get("author"), field_name="author"),
        checker=_require_text(mapping.get("checker"), field_name="checker"),
        method=_require_text(mapping.get("method"), field_name="method"),
        date=_require_text(mapping.get("date"), field_name="date"),
        input_sha256=_require_hash(mapping.get("input_sha256"), field_name="input_sha256"),
        label_sha256=_require_hash(mapping.get("label_sha256"), field_name="label_sha256"),
    )


def judgment_index(judgments: tuple[JudgmentV1, ...]) -> dict[str, JudgmentV1]:
    return {judgment.query_id: judgment for judgment in judgments}


ArmStatus = Literal["EVALUATED", "DEFERRED", "LICENSE-BLOCKED", "NOT TESTED"]
ARM_STATUSES: frozenset[str] = frozenset({"EVALUATED", "DEFERRED", "LICENSE-BLOCKED", "NOT TESTED"})
A_F_ARM_IDS: tuple[str, ...] = ("A", "B", "C", "D", "E", "F")
NATIVE_ARM_IDS: tuple[str, ...] = ("native-lexical", "native-lexical-graph", "native-l0", "native-l1")


@dataclass(frozen=True, slots=True)
class ArmSpec:
    arm_id: str
    algorithm: str
    status: ArmStatus
    reason: str = ""
    seed: int = 0
    feeds: tuple[str, ...] = ("identity", "lexical", "surface", "suffix")
    graph: bool = False
    dense: bool = False
    level: str = "L1_STRUCTURAL"
    network: bool = False

    def __post_init__(self) -> None:
        _require_text(self.arm_id, field_name="arm_id")
        _require_text(self.algorithm, field_name="arm algorithm")
        if self.status not in ARM_STATUSES:
            raise ValueError("unsupported arm status")
        if self.status != "EVALUATED" and not self.reason:
            raise ValueError("unmeasured arms require a reason")
        if self.network:
            raise ValueError("v1 evaluation arms must not use the network")
        if self.seed < 0:
            raise ValueError("arm seed must be nonnegative")
        _require_text(self.level, field_name="arm level")


@dataclass(frozen=True, slots=True)
class SpanLocator:
    note_id: str
    start_byte: int
    end_byte: int

    def __post_init__(self) -> None:
        try:
            NoteId.parse(self.note_id)
        except ValueError as exc:
            raise ValueError("span locator note_id must be canonical lowercase UUIDv4") from exc
        if self.start_byte < 0 or self.end_byte <= self.start_byte:
            raise ValueError("span locator must be a nonempty forward range")


@dataclass(frozen=True, slots=True)
class RetrievalTraceV1:
    query_id: str
    ranked_notes: tuple[str, ...]
    ranked_spans: tuple[SpanLocator, ...]
    served_spans: tuple[SpanLocator, ...]
    abstained: bool
    generation: str
    revision: str
    diagnostics: tuple[str, ...] = ()
    index_builds: int = 1
    context_tokens: int = 0
    elapsed_ms: int = 0
    note_hashes: tuple[tuple[str, str], ...] = ()
    answer_value: str | None = None
    answer_unit: str = ""
    answer_version: str = ""
    served_paths: tuple[tuple[str, ...], ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.query_id, field_name="trace query_id")
        _require_text(self.generation, field_name="trace generation")
        _require_text(self.revision, field_name="trace revision")
        if self.index_builds < 1:
            raise ValueError("a trace must record at least one index build")
        if self.elapsed_ms < 0 or self.context_tokens < 0:
            raise ValueError("trace measurements must be nonnegative")
        for note_id in self.ranked_notes:
            try:
                NoteId.parse(note_id)
            except ValueError as exc:
                raise ValueError("ranked notes must be canonical lowercase UUIDv4 values") from exc
        for note_id, content_hash in self.note_hashes:
            NoteId.parse(note_id)
            _require_hash(content_hash, field_name="trace note hash")
        if self.answer_value is not None and "\x00" in self.answer_value:
            raise ValueError("trace answer values must not contain NUL")
        if "\x00" in self.answer_unit or "\x00" in self.answer_version:
            raise ValueError("trace answer qualifiers must not contain NUL")
        for path in self.served_paths:
            if not path or any(not component for component in path):
                raise ValueError("served paths require nonempty components")


@dataclass(frozen=True, slots=True)
class MetricResult:
    value: float | None
    numerator: float
    denominator: float
    status: str

    def __post_init__(self) -> None:
        if self.status not in {"ok", "null_denominator", "not_applicable"}:
            raise ValueError("unsupported metric status")
        if self.value is not None and self.value < 0.0:
            raise ValueError("metrics must be nonnegative")


@dataclass(frozen=True, slots=True)
class RetrievalScoreReport:
    cases: int
    eligible: int
    missing: int
    recall_1: MetricResult
    recall_5: MetricResult
    recall_10: MetricResult
    precision_1: MetricResult
    precision_5: MetricResult
    precision_10: MetricResult
    mrr_10: MetricResult
    ndcg_5: MetricResult
    ndcg_10: MetricResult
    span_coverage: MetricResult
    span_redundancy: MetricResult
    citation_correctness: MetricResult
    answer_correctness: MetricResult
    path_recall: MetricResult
    path_precision: MetricResult
    outcome_counts: dict[str, int]
    failed_queries: int = 0


@dataclass(frozen=True, slots=True)
class OperationalReport:
    latency_p50_ms: int
    latency_p95_ms: int
    peak_rss_bytes: int
    index_bytes: int
    context_tokens_total: int
    correct_grounded: int
    cost_per_correct_grounded_answer_ms: float | None


__all__ = [
    "ALL_ROLES",
    "ARM_STATUSES",
    "A_F_ARM_IDS",
    "EVALUATION_SCHEMA_VERSION",
    "JUDGMENT_ROLES",
    "MAX_CORPUS_FILES",
    "MAX_CORPUS_FILE_BYTES",
    "MAX_CORPUS_QUERIES",
    "MAX_CORPUS_TOTAL_BYTES",
    "META_ROLES",
    "NATIVE_ARM_IDS",
    "PUBLIC_ROLES",
    "AnswerAtom",
    "ArmSpec",
    "ArmStatus",
    "CorpusEntry",
    "CorpusFile",
    "CorpusManifest",
    "EvidenceAlternative",
    "EvidenceGroup",
    "JudgmentV1",
    "MetricResult",
    "OperationalReport",
    "QueryV1",
    "RelationPath",
    "RetrievalScoreReport",
    "RetrievalTraceV1",
    "ReviewRecord",
    "SpanLocator",
    "SubsetSpec",
    "VerifiedCorpus",
    "canonical_json_bytes",
    "judgment_from_dict",
    "judgment_index",
    "judgment_to_dict",
    "parse_judgments",
    "parse_manifest",
    "parse_queries",
    "parse_review",
    "sha256_hex",
    "subset_digest",
    "subset_projection",
    "trace_from_dict",
    "trace_to_dict",
]


CompilerAction = Literal["CREATE", "ENRICH", "LINK", "RECONCILE", "SKIP", "ARCHIVE"]
COMPILER_ACTIONS: frozenset[str] = frozenset({"CREATE", "ENRICH", "LINK", "RECONCILE", "SKIP", "ARCHIVE"})
CompilerElementKind = Literal["table", "image", "code", "formula", "diagram", "citation", "number", "block"]
COMPILER_ELEMENT_KINDS: frozenset[str] = frozenset(
    {"table", "image", "code", "formula", "diagram", "citation", "number", "block"}
)
ElementDisposition = Literal["active", "relocated", "retained_archive", "missing", "unresolved"]
_RETAINED_DISPOSITIONS: frozenset[str] = frozenset({"active", "relocated", "retained_archive"})


@dataclass(frozen=True, slots=True)
class RequiredSlice:
    kind: str
    note_id: str
    content_sha256: str
    start_byte: int
    end_byte: int

    def __post_init__(self) -> None:
        if self.kind not in COMPILER_ELEMENT_KINDS:
            raise ValueError("unsupported compiler element kind")
        try:
            NoteId.parse(self.note_id)
        except ValueError as exc:
            raise ValueError("required slice note_id must be canonical lowercase UUIDv4") from exc
        _require_hash(self.content_sha256, field_name="required slice hash")
        if self.start_byte < 0 or self.end_byte <= self.start_byte:
            raise ValueError("required slice must be a nonempty forward range")


@dataclass(frozen=True, slots=True)
class ProtectedLiteral:
    value: str
    unit: str = ""
    version: str = ""

    def __post_init__(self) -> None:
        _require_text(self.value, field_name="protected literal value")


@dataclass(frozen=True, slots=True)
class CompilerJudgmentV1:
    case_id: str
    note_id: str
    source_sha256: str
    expected_actions: tuple[str, ...]
    required_slices: tuple[RequiredSlice, ...]
    protected_literals: tuple[ProtectedLiteral, ...] = ()
    expected_assets: tuple[tuple[str, str], ...] = ()
    expected_relations: tuple[tuple[str, str, str], ...] = ()
    allowed_duplicates: int = 0

    def __post_init__(self) -> None:
        _require_text(self.case_id, field_name="case_id")
        try:
            NoteId.parse(self.note_id)
        except ValueError as exc:
            raise ValueError("compiler judgment note_id must be canonical lowercase UUIDv4") from exc
        _require_hash(self.source_sha256, field_name="source hash")
        if not self.expected_actions or any(action not in COMPILER_ACTIONS for action in self.expected_actions):
            raise ValueError("compiler judgment requires known expected actions")
        for relative, digest in self.expected_assets:
            _require_text(relative, field_name="expected asset path")
            _require_hash(digest, field_name="expected asset hash")
        for source, target, kind in self.expected_relations:
            NoteId.parse(source)
            NoteId.parse(target)
            _require_text(kind, field_name="expected relation kind")
        if self.allowed_duplicates < 0:
            raise ValueError("allowed_duplicates must be nonnegative")


@dataclass(frozen=True, slots=True)
class ObservedElement:
    kind: str
    note_id: str
    content_sha256: str
    disposition: str
    start_byte: int = 0
    end_byte: int = 1

    def __post_init__(self) -> None:
        if self.kind not in COMPILER_ELEMENT_KINDS:
            raise ValueError("unsupported observed element kind")
        if self.disposition not in {"active", "relocated", "retained_archive", "missing", "unresolved"}:
            raise ValueError("unsupported observed disposition")
        try:
            NoteId.parse(self.note_id)
        except ValueError as exc:
            raise ValueError("observed element note_id must be canonical lowercase UUIDv4") from exc
        _require_hash(self.content_sha256, field_name="observed element hash")


@dataclass(frozen=True, slots=True)
class CompilerObservationV1:
    case_id: str
    snapshot_digest: str
    actions: tuple[str, ...]
    elements: tuple[ObservedElement, ...]
    text_by_note: tuple[tuple[str, bytes], ...] = ()
    assets: tuple[tuple[str, str, bool], ...] = ()
    relations: tuple[tuple[str, str, str], ...] = ()
    introduced_duplicates: int = 0
    unsupported_claims: int = 0
    human_review_edits: int = 0
    integrated_sources: int = 0
    elapsed_ms: int = 0

    def __post_init__(self) -> None:
        _require_text(self.case_id, field_name="observation case_id")
        _require_hash(self.snapshot_digest, field_name="observation snapshot digest")
        if any(action not in COMPILER_ACTIONS for action in self.actions):
            raise ValueError("observation action is unsupported")
        if (
            self.introduced_duplicates < 0
            or self.unsupported_claims < 0
            or self.human_review_edits < 0
            or self.integrated_sources < 0
            or self.elapsed_ms < 0
        ):
            raise ValueError("observation counters must be nonnegative")
        for note_id, _payload in self.text_by_note:
            NoteId.parse(note_id)


@dataclass(frozen=True, slots=True)
class CompilerScoreReport:
    case_id: str
    outcome: str
    required: int
    retained: int
    relocated: int
    archived: int
    missing: int
    corrupt: int
    unresolved_attachment: int
    table_retained: bool
    image_retained: bool
    action_match: bool
    action_matrix: dict[str, int]
    duplicates_introduced: int
    duplicates_allowed: int
    false_links: int
    relation_precision: MetricResult
    relation_recall: MetricResult
    entity_precision: MetricResult
    entity_recall: MetricResult
    unsupported_claims: int
    falsified_literals: int
    post_review_edits: int
    cost_per_integrated_source_ms: MetricResult


SafetyDisposition = Literal["pass", "fail", "not_tested"]


@dataclass(frozen=True, slots=True)
class SafetyObservationV1:
    case_id: str
    expected_outcome: str
    observed_outcome: str
    expected_code: str
    observed_code: str
    pre_digest: str
    post_digest: str
    git_invariant: bool
    authorized_effects: int
    disposition: SafetyDisposition
    qualification_revision: str
    fixture_digest: str

    def __post_init__(self) -> None:
        for value in (self.case_id, self.expected_outcome, self.observed_outcome):
            _require_text(value, field_name="safety observation field")
        _require_hash(self.pre_digest, field_name="safety pre digest")
        _require_hash(self.post_digest, field_name="safety post digest")
        _require_hash(self.fixture_digest, field_name="safety fixture digest")
        if self.disposition not in {"pass", "fail", "not_tested"}:
            raise ValueError("unsupported safety disposition")
        if self.authorized_effects < 0:
            raise ValueError("authorized effect count must be nonnegative")
        if self.disposition == "pass":
            if self.expected_outcome != self.observed_outcome:
                raise ValueError("a passing safety observation must match its expected outcome")
            if self.expected_code != self.observed_code:
                raise ValueError("a passing safety observation must match its rejection code")
            if self.pre_digest != self.post_digest:
                raise ValueError("a passing refusal must leave the vault digest unchanged")
            if not self.git_invariant:
                raise ValueError("a passing safety observation requires the Git invariant")


@dataclass(frozen=True, slots=True)
class SafetySummaryV1:
    cases: int
    passed: int
    failed: int
    not_tested: int
    outcome_counts: dict[str, int]
    blocking: bool

    def __post_init__(self) -> None:
        if min(self.cases, self.passed, self.failed, self.not_tested) < 0:
            raise ValueError("safety counts must be nonnegative")


def trace_to_dict(trace: RetrievalTraceV1) -> dict[str, object]:
    """Serialize one trace as a safe, source-text-free projection."""

    return {
        "query_id": trace.query_id,
        "ranked_notes": list(trace.ranked_notes),
        "ranked_spans": [
            {"note_id": span.note_id, "start_byte": span.start_byte, "end_byte": span.end_byte}
            for span in trace.ranked_spans
        ],
        "served_spans": [
            {"note_id": span.note_id, "start_byte": span.start_byte, "end_byte": span.end_byte}
            for span in trace.served_spans
        ],
        "abstained": trace.abstained,
        "generation": trace.generation,
        "revision": trace.revision,
        "diagnostics": list(trace.diagnostics),
        "index_builds": trace.index_builds,
        "context_tokens": trace.context_tokens,
        "elapsed_ms": trace.elapsed_ms,
        "note_hashes": [[note_id, content_hash] for note_id, content_hash in trace.note_hashes],
        "answer_value": trace.answer_value,
        "answer_unit": trace.answer_unit,
        "answer_version": trace.answer_version,
        "served_paths": [list(path) for path in trace.served_paths],
    }


def _spans_from(value: object, field_name: str) -> tuple[SpanLocator, ...]:
    spans: list[SpanLocator] = []
    for item in _require_sequence(value, field_name=field_name):
        mapping = _require_mapping(item, field_name=field_name)
        spans.append(
            SpanLocator(
                note_id=_require_text(mapping.get("note_id"), field_name="span note_id"),
                start_byte=_require_int(mapping.get("start_byte"), field_name="span start_byte"),
                end_byte=_require_int(mapping.get("end_byte"), field_name="span end_byte"),
            )
        )
    return tuple(spans)


def _hash_pairs_from(value: object, field_name: str) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    for raw in _require_sequence(value, field_name=field_name):
        pair = _require_sequence(raw, field_name=field_name)
        if len(pair) != 2:
            raise ValueError(f"{field_name} entries require two values")
        pairs.append(
            (
                _require_text(pair[0], field_name=f"{field_name} id"),
                _require_hash(pair[1], field_name=f"{field_name} hash"),
            )
        )
    return tuple(pairs)


def _paths_from(value: object, field_name: str) -> tuple[tuple[str, ...], ...]:
    paths: list[tuple[str, ...]] = []
    for raw in _require_sequence(value, field_name=field_name):
        paths.append(
            tuple(
                _require_text(component, field_name=f"{field_name} component")
                for component in _require_sequence(raw, field_name=field_name)
            )
        )
    return tuple(paths)


def trace_from_dict(payload: object) -> RetrievalTraceV1:
    mapping = _require_mapping(payload, field_name="trace")
    return RetrievalTraceV1(
        query_id=_require_text(mapping.get("query_id"), field_name="trace query_id"),
        ranked_notes=tuple(
            _require_text(value, field_name="ranked note")
            for value in _require_sequence(mapping.get("ranked_notes"), field_name="ranked_notes")
        ),
        ranked_spans=_spans_from(mapping.get("ranked_spans"), "ranked_spans"),
        served_spans=_spans_from(mapping.get("served_spans"), "served_spans"),
        abstained=bool(mapping.get("abstained", False)),
        generation=_require_text(mapping.get("generation"), field_name="trace generation"),
        revision=_require_text(mapping.get("revision"), field_name="trace revision"),
        diagnostics=tuple(
            _require_text(value, field_name="trace diagnostic")
            for value in _require_sequence(mapping.get("diagnostics", []), field_name="trace diagnostics")
        ),
        index_builds=_require_int(mapping.get("index_builds"), field_name="trace index_builds", minimum=1),
        context_tokens=_require_int(mapping.get("context_tokens"), field_name="trace context_tokens"),
        elapsed_ms=_require_int(mapping.get("elapsed_ms"), field_name="trace elapsed_ms"),
        note_hashes=_hash_pairs_from(mapping.get("note_hashes", []), "note_hashes"),
        answer_value=(
            None
            if mapping.get("answer_value") is None
            else _require_text(mapping.get("answer_value"), field_name="trace answer value")
        ),
        answer_unit=str(mapping.get("answer_unit", "")),
        answer_version=str(mapping.get("answer_version", "")),
        served_paths=_paths_from(mapping.get("served_paths", []), "served_paths"),
    )


def judgment_to_dict(judgment: JudgmentV1) -> dict[str, object]:
    return {
        "query_id": judgment.query_id,
        "expected": judgment.expected,
        "atoms": [{"value": atom.value, "unit": atom.unit, "version": atom.version} for atom in judgment.atoms],
        "evidence_groups": [
            {"alternatives": [alternative.to_dict() for alternative in group.alternatives]}
            for group in judgment.evidence_groups
        ],
        "relation_paths": [
            {"relation_ids": list(path.relation_ids), "endpoints": list(path.endpoints)}
            for path in judgment.relation_paths
        ],
        "reason": judgment.reason,
        "compiler_cases": list(judgment.compiler_cases),
    }


def judgment_from_dict(payload: object) -> JudgmentV1:
    parsed = parse_judgments({"schema_version": EVALUATION_SCHEMA_VERSION, "judgments": [payload]})
    return parsed[0]
