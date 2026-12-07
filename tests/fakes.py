"""Test-only fakes. This module is never shipped in the wheel."""

from __future__ import annotations

from dataclasses import dataclass, field

from knot_base.domain.changes import (
    ApplyPermit,
    ApplyReceipt,
    ApplyRequest,
    ChangeSet,
    CheckoutBinding,
    ProposalVersion,
    ReviewDecision,
    ReviewRequest,
    changeset_digest,
    revision_digest,
)
from knot_base.domain.identity import (
    BlobKey,
    CacheKey,
    ContentHash,
    JobId,
    NoteId,
    Revision,
    SourceId,
    VaultRelativePath,
)
from knot_base.domain.records import (
    AuditEvent,
    BlobRef,
    CanonicalRef,
    CompileRequest,
    CompileResult,
    Edge,
    EdgeCandidate,
    EmbeddingModelInfo,
    EmbeddingRequest,
    Entry,
    GraphBatch,
    JobSpec,
    JobStatus,
    LinkQuery,
    LLMReply,
    LLMRequest,
    NoteSnapshot,
    ParsedDocument,
    RetrievalQuery,
    SearchHit,
    SourceRef,
    VaultSnapshot,
    Vector,
)
from knot_base.domain.results import Err, Ok, Result, err


@dataclass
class FakeVaultRepository:
    snapshot_value: VaultSnapshot
    notes: dict[str, bytes] = field(default_factory=dict)

    def snapshot(self) -> Result[VaultSnapshot]:
        return Ok(self.snapshot_value)

    def read(self, path: VaultRelativePath, at: Revision) -> Result[NoteSnapshot]:
        raw = self.notes.get(str(path))
        if raw is None:
            return err("NOT_FOUND")
        entry = next((item for item in self.snapshot_value.entries if item.path == path), None)
        if entry is None:
            return err("STALE_REVISION")
        return Ok(NoteSnapshot(entry=entry, raw_bytes=raw))


@dataclass
class FakeDocumentParser:
    parsed: dict[str, ParsedDocument] = field(default_factory=dict)

    def parse(self, source: SourceRef, content: bytes) -> Result[ParsedDocument]:
        if ContentHash.of_bytes(content) != source.content_hash:
            return err("INVALID_ARGUMENT")
        document = self.parsed.get(source.content_hash.value)
        if document is None:
            return err("INVALID_ARGUMENT")
        return Ok(document)


@dataclass
class FakeSourceStore:
    values: dict[str, bytes] = field(default_factory=dict)

    def read(self, ref: SourceRef, limit: int) -> Result[bytes]:
        raw = self.values.get(ref.content_hash.value)
        if raw is None:
            return err("NOT_FOUND")
        if len(raw) > limit:
            return err("INVALID_ARGUMENT")
        return Ok(raw)

    def stage_local(self, content: bytes, media_type: str) -> Result[SourceRef]:
        digest = ContentHash.of_bytes(content)
        self.values[digest.value] = content
        return Ok(SourceRef(SourceId(digest.value[:32]), digest, media_type, len(content)))


@dataclass
class FakeKnowledgeRepository:
    notes: dict[str, CanonicalRef] = field(default_factory=dict)
    links: dict[str, tuple[CanonicalRef, ...]] = field(default_factory=dict)

    def get(self, note_id: NoteId, at: Revision) -> Result[NoteSnapshot]:
        ref = self.notes.get(note_id.value)
        if ref is None:
            return err("NOT_FOUND")
        return Ok(NoteSnapshot(entry=_entry(ref), raw_bytes=b""))

    def resolve(self, link: LinkQuery, at: Revision) -> Result[tuple[CanonicalRef, ...]]:
        return Ok(self.links.get(link.text, ()))


def _entry(ref: CanonicalRef) -> Entry:
    return Entry(path=ref.path, raw_hash=ref.raw_hash, size=0, note_id=ref.note_id)


@dataclass
class FakeGraphRepository:
    batches: list[GraphBatch] = field(default_factory=list)

    def neighbors(self, note_id: NoteId, at: Revision, limit: int) -> Result[tuple[Edge, ...]]:
        return Ok(())

    def replace_derived(self, batch: GraphBatch) -> Result[None]:
        self.batches.append(batch)
        return Ok(None)


@dataclass
class FakeRetrievalProvider:
    hits: tuple[SearchHit, ...] = ()

    def search(self, query: RetrievalQuery) -> Result[tuple[SearchHit, ...]]:
        return Ok(self.hits[: query.limit])


@dataclass
class FakeCacheStore:
    values: dict[str, BlobRef] = field(default_factory=dict)

    def get(self, key: CacheKey) -> Result[BlobRef | None]:
        return Ok(self.values.get(key))

    def put(self, key: CacheKey, content: bytes) -> Result[BlobRef]:
        digest = ContentHash.of_bytes(content)
        blob = BlobRef(BlobKey(key), digest, len(content))
        self.values[key] = blob
        return Ok(blob)


@dataclass
class FakeAuditStore:
    events: list[AuditEvent] = field(default_factory=list)

    def append(self, event: AuditEvent) -> Result[None]:
        self.events.append(event)
        return Ok(None)

    def read(self, after: int, limit: int) -> Result[tuple[AuditEvent, ...]]:
        return Ok(tuple(event for event in self.events if event.sequence > after)[:limit])


@dataclass
class FakeJobRunner:
    jobs: dict[str, JobStatus] = field(default_factory=dict)

    def submit(self, spec: JobSpec) -> Result[JobId]:
        identifier = JobId(f"job-{len(self.jobs)}")
        self.jobs[identifier] = JobStatus(job_id=identifier, state="queued")
        return Ok(identifier)

    def status(self, job_id: JobId) -> Result[JobStatus]:
        status = self.jobs.get(job_id)
        if status is None:
            return err("NOT_FOUND")
        return Ok(status)


@dataclass
class FakeKnowledgeCompiler:
    result: CompileResult = field(default_factory=lambda: CompileResult(issues=(), changesets=()))
    revision: Revision | None = None

    def compile(self, request: CompileRequest) -> Result[CompileResult]:
        self.revision = request.base_revision
        return Ok(self.result)


@dataclass
class FakeEmbeddingProvider:
    def embed(self, request: EmbeddingRequest) -> Result[tuple[Vector, ...]]:
        return Ok(tuple(Vector(values=(1.0, 0.0)) for _ in request.texts))

    def model_info(self) -> Result[EmbeddingModelInfo]:
        return Ok(
            EmbeddingModelInfo(
                model_id="fake-embed",
                model_version="1",
                dimensions=2,
                pooling="mean",
                license_id="CC0-1.0",
            )
        )


@dataclass
class FakeLLMProvider:
    reply: str = "inert reply"

    def complete(self, request: LLMRequest) -> Result[LLMReply]:
        return Ok(LLMReply(text=self.reply, model=request.model))


@dataclass
class FakeGraphExtractionProvider:
    edges: tuple[EdgeCandidate, ...] = ()

    def extract(self, document: ParsedDocument) -> Result[tuple[EdgeCandidate, ...]]:
        return Ok(self.edges)


@dataclass
class FakeProposalStore:
    changes: dict[tuple[str, int], ChangeSet] = field(default_factory=dict)

    def save_draft(self, change: ChangeSet) -> Result[ProposalVersion]:
        version = ProposalVersion(change.proposal_id, change.revision_number, changeset_digest(change))
        self.changes[(str(change.proposal_id), change.revision_number)] = change
        return Ok(version)

    def load(self, version: ProposalVersion) -> Result[ChangeSet]:
        change = self.changes.get((str(version.proposal_id), version.revision_number))
        if change is None:
            return err("NOT_FOUND")
        return Ok(change)


@dataclass
class FakeReviewGateway:
    decisions: dict[tuple[str, int], ReviewDecision] = field(default_factory=dict)

    def review(self, request: ReviewRequest) -> Result[ReviewDecision]:
        key = (str(request.version.proposal_id), request.version.revision_number)
        decision = self.decisions.get(key)
        if decision is None:
            return err("APPROVAL_REQUIRED")
        return Ok(decision)

    def record(self, decision: ReviewDecision) -> None:
        self.decisions[(str(decision.version.proposal_id), decision.version.revision_number)] = decision


class FakePermitVerifier:
    def __init__(self, gateway: FakeReviewGateway) -> None:
        self.gateway = gateway
        self.issued: dict[tuple[str, int], ApplyPermit] = {}
        self.claimed: set[tuple[str, int]] = set()

    def verify(self, request: ApplyRequest) -> Result[ApplyPermit]:
        key = (str(request.version.proposal_id), request.version.revision_number)
        decision = self.gateway.decisions.get(key)
        if decision is None:
            return err("APPROVAL_REQUIRED")
        if not decision.approved:
            return err("APPROVAL_INVALID")
        if (
            decision.version != request.version
            or decision.change_digest != request.change_digest
            or decision.permission_scope != request.permission_scope
            or decision.checkout != request.checkout
            or decision.session_challenge != request.session_challenge
        ):
            return err("APPROVAL_INVALID")
        if key in self.claimed:
            return err("APPROVAL_INVALID")
        permit = ApplyPermit._issue(request, lambda: self._claim(key))
        self.issued[key] = permit
        return Ok(permit)

    def _claim(self, key: tuple[str, int]) -> Result[None]:
        if key in self.claimed:
            return err("APPROVAL_INVALID")
        self.claimed.add(key)
        return Ok(None)


@dataclass
class FakeChangeApplier:
    checkout: CheckoutBinding
    verifier: FakePermitVerifier
    blob_contents: dict[str, bytes]
    state: dict[str, bytes] = field(default_factory=dict)
    receipts: dict[tuple[str, int], ApplyReceipt] = field(default_factory=dict)
    busy: bool = False
    recovery: bool = False

    def revision(self) -> Revision:
        entries = [
            (VaultRelativePath(path), ContentHash.of_bytes(content)) for path, content in sorted(self.state.items())
        ]
        return revision_digest(entries, "fake-vault")

    def apply(self, change: ChangeSet, permit: ApplyPermit) -> Result[ApplyReceipt]:
        if self.busy:
            return err("BUSY")
        if self.recovery:
            return err("RECOVERY_REQUIRED")
        digest = changeset_digest(change)
        request = permit.request
        key = (str(change.proposal_id), change.revision_number)
        if (
            request.change_digest != digest
            or request.version.digest != digest
            or request.checkout != self.checkout
            or self.verifier.issued.get(key) is not permit
        ):
            return err("APPROVAL_INVALID")

        existing = self.receipts.get(key)
        if existing is not None:
            if existing.change_digest == digest and self.revision() == existing.resulting_revision:
                return Ok(ApplyReceipt(digest, "already_applied", existing.resulting_revision))
            return err("RECOVERY_REQUIRED")

        claimed = permit.claim()
        if isinstance(claimed, Err):
            return claimed

        for operation in change.operations:
            if operation.kind == "create":
                content = self.blob_contents.get(str(operation.blob.key))
                if content is None:
                    return err("NOT_FOUND")
                if str(operation.target) in self.state:
                    return err("DESTINATION_CONFLICT")
                self.state[str(operation.target)] = content
            elif operation.kind == "replace":
                content = self.blob_contents.get(str(operation.blob.key))
                if content is None:
                    return err("NOT_FOUND")
                if ContentHash.of_bytes(self.state.get(str(operation.target), b"")) != operation.expected_hash:
                    return err("STALE_REVISION")
                self.state[str(operation.target)] = content
            elif operation.kind == "move" or operation.kind == "archive":
                content = self.state.pop(str(operation.source), None)
                if content is None:
                    return err("NOT_FOUND")
                self.state[str(operation.target)] = content
            elif operation.kind == "publish_metadata":
                content = self.blob_contents.get(str(operation.blob.key))
                if content is None:
                    return err("NOT_FOUND")
                self.state[str(operation.target)] = content

        resulting = self.revision()
        receipt = ApplyReceipt(digest, "applied", resulting)
        self.receipts[key] = receipt
        return Ok(receipt)
