"""Application orchestration for draft-only knowledge compilation.

The service composes frozen input, bounded retrieval, pure decisions, optional authorized
inference suggestions, byte-slice rendering, lineage verification and local draft
publication. It never receives a canonical writer, approval gateway or apply permit.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from knot_base.application.compiler_cache import (
    CompilerCache,
    decisions_from_payload,
    decisions_to_payload,
    stage_key,
)
from knot_base.application.compiler_decisions import decide_topics
from knot_base.application.compiler_draft import stage_compilation
from knot_base.application.compiler_inference import build_inference_preview, infer
from knot_base.application.compiler_lineage import validate_lineage
from knot_base.application.compiler_materialization import (
    MaterializationState,
    build_materialization_records,
    prior_materialization,
)
from knot_base.application.compiler_render import render_draft
from knot_base.application.compiler_retrieval import CompilerSearch, gather_grounded_topics
from knot_base.application.compiler_snapshot import compilation_policy_digest, freeze_inputs
from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.compilation import (
    CompilationInput,
    CompilationLimits,
    CompilationSnapshot,
    DraftOutcome,
    ExistingArticle,
    InferencePreview,
    InferenceProfile,
    PreviewSummary,
    TopicDecision,
)
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.results import Err, Ok, Result, err, ok
from knot_base.ports import (
    GuardedNoteReader,
    LLMProvider,
    SourceByteReader,
    SourceImporter,
    StructuredDocumentParser,
)


def _materialization_complete(
    prior: MaterializationState,
    snapshot: CompilationSnapshot,
    rendered: object,
) -> bool:
    overview = prior.output_for("overview")
    if overview is None or overview.note_id != snapshot.note_id or overview.content_hash != snapshot.raw_hash:
        return False
    for output in getattr(rendered, "outputs", ()):
        if output.slot is None or output.slot in {"overview", "archive"}:
            continue
        expected = prior.output_for(output.slot)
        if (
            expected is None
            or expected.note_id != output.note_id
            or expected.content_hash != ContentHash.of_bytes(output.raw)
        ):
            return False
    return True


class CompilerService:
    def __init__(
        self,
        view: RetrievalSnapshot,
        parser: StructuredDocumentParser,
        guarded_reads: GuardedNoteReader,
        source_reader: SourceByteReader,
        importer: SourceImporter,
        search: CompilerSearch,
        cache: CompilerCache,
        *,
        git_head: str,
        checkout_binding: CheckoutBinding,
        limits: CompilationLimits | None = None,
        profile: InferenceProfile | None = None,
        provider: LLMProvider | None = None,
        secret: str | None = None,
        allow_graph: bool = False,
        readiness: Callable[[], Result[None]] | None = None,
    ) -> None:
        self._view = view
        self._parser = parser
        self._guarded_reads = guarded_reads
        self._source_reader = source_reader
        self._importer = importer
        self._search = search
        self._cache = cache
        self._git_head = git_head
        self._checkout_binding = checkout_binding
        self._limits = limits if limits is not None else CompilationLimits()
        self._profile = profile
        self._provider = provider
        self._secret = secret
        self._allow_graph = allow_graph
        self._readiness = readiness

    def _snapshot(self, request: CompilationInput) -> Result[CompilationSnapshot]:
        return freeze_inputs(
            request,
            self._view,
            self._parser,
            self._guarded_reads,
            self._source_reader,
            self._importer,
            git_head=self._git_head,
            checkout_binding=self._checkout_binding,
            policy_digest=compilation_policy_digest(self._limits),
            limits=self._limits,
        )

    def analyse(
        self,
        request: CompilationInput,
        *,
        use_inference: bool,
        consents: tuple[ContentHash, ...] = (),
        perform_inference: bool = True,
    ) -> Result[tuple[CompilationSnapshot, tuple[TopicDecision, ...], InferencePreview | None]]:
        snapshot_result = self._snapshot(request)
        if isinstance(snapshot_result, Err):
            return snapshot_result
        snapshot = snapshot_result.value
        if self._readiness is not None:
            ready = self._readiness()
            if isinstance(ready, Err):
                return ready
        decisions_key = stage_key(
            snapshot,
            "decisions",
            extra={
                "generation": self._view.generation,
                "graph": self._allow_graph,
                "compiler_schema": 1,
            },
        )
        if not use_inference:
            cached = self._cache.load_checkpoint(decisions_key)
            # Disposable checkpoints are best-effort: an absent, unsafe or unreadable
            # cache is a miss and never trusted. Draft data still fails closed in show.
            if isinstance(cached, Ok) and cached.value is not None:
                decoded = decisions_from_payload(cached.value.payload.get("decisions"))
                if isinstance(decoded, Ok):
                    return ok((snapshot, decoded.value, None))
        grounded = gather_grounded_topics(
            snapshot,
            self._search,
            self._limits,
            allow_graph=self._allow_graph,
        )
        if isinstance(grounded, Err):
            return grounded
        decisions = decide_topics(snapshot, grounded.value, limits=self._limits)
        if not use_inference:
            # Checkpoints are rebuildable: a failed write must not fail the compile.
            self._cache.store_checkpoint(
                decisions_key,
                "decisions",
                snapshot.key,
                {"decisions": decisions_to_payload(decisions)},
            )
        inference_preview: InferencePreview | None = None
        if use_inference:
            if self._profile is None or self._provider is None:
                return err("UNAVAILABLE")
            inference_preview = build_inference_preview(
                snapshot,
                grounded.value,
                self._profile,
                secret=self._secret,
            )
            if not perform_inference:
                return ok((snapshot, decisions, inference_preview))
            allowed_topics = frozenset(topic.group.key for topic in grounded.value)
            allowed_evidence = frozenset(
                f"{citation.note_id}:{citation.span.start_byte}-{citation.span.end_byte}"
                for topic in grounded.value
                for citation in topic.citations
            )
            suggestions = infer(
                inference_preview,
                consents,
                inference_preview.budget,
                self._provider,
                allowed_topics=allowed_topics,
                allowed_evidence=allowed_evidence,
            )
            if isinstance(suggestions, Err):
                return suggestions
            decisions = decide_topics(
                snapshot,
                grounded.value,
                suggestions.value,
                limits=self._limits,
            )
        return ok((snapshot, decisions, inference_preview))

    def preview(self, request: CompilationInput, *, use_inference: bool = False) -> Result[PreviewSummary]:
        analysed = self.analyse(request, use_inference=use_inference, perform_inference=False)
        if isinstance(analysed, Err):
            return analysed
        snapshot, decisions, inference = analysed.value
        counts: dict[str, int] = {}
        for decision in decisions:
            counts[decision.action] = counts.get(decision.action, 0) + 1
        diagnostics = tuple(sorted({diagnostic.code for diagnostic in snapshot.diagnostics}))
        return ok(
            PreviewSummary(
                snapshot_key=snapshot.key,
                subject_ref=snapshot.subject_ref,
                complete=snapshot.complete,
                revision=snapshot.revision,
                generation=self._view.generation,
                topic_count=len({decision.topic_key for decision in decisions}),
                grounded_count=sum(1 for decision in decisions if decision.action != "SKIP"),
                action_counts=tuple(sorted(counts.items())),
                new_notes=counts.get("CREATE", 0),
                diagnostics=diagnostics,
                inference=inference,
            )
        )

    def stage(
        self,
        request: CompilationInput,
        consents: tuple[ContentHash, ...],
        *,
        use_inference: bool = False,
        synthetic: bool = False,
    ) -> Result[DraftOutcome]:
        analysed = self.analyse(request, use_inference=use_inference, consents=consents)
        if isinstance(analysed, Err):
            return analysed
        snapshot, decisions, inference = analysed.value
        prior = MaterializationState()
        if snapshot.note_id is not None:
            prior = prior_materialization(self._view.knowledge, snapshot.note_id)
            planned = {
                decision.target_slot
                for decision in decisions
                if decision.action == "CREATE" and decision.target_slot is not None
            }
            if planned & set(prior.ambiguous_slots):
                return err("IDENTITY_CONFLICT")
        allocations: dict[str, NoteId] = {}
        slots = {
            decision.target_slot
            for decision in decisions
            if decision.action == "CREATE" and decision.target_slot is not None
        }
        archive_mode = isinstance(snapshot.input, ExistingArticle) and snapshot.input.identity_mode == "archive"
        if snapshot.note_id is None or archive_mode:
            slots.add("overview")
        for slot in sorted(slots):
            reusable = prior.note_for(slot)
            if reusable is not None:
                allocations[slot] = reusable
                continue
            allocated = self._cache.allocate_note_id(
                checkout=snapshot.checkout_binding.fingerprint.value,
                subject_ref=snapshot.subject_ref,
                slot=slot,
                factory=lambda: NoteId.from_uuid(uuid.uuid4()),
            )
            if isinstance(allocated, Err):
                return allocated
            allocations[slot] = allocated.value
        rendered = render_draft(snapshot, decisions, allocations, view=self._view)
        if isinstance(rendered, Err):
            return rendered
        coverage = validate_lineage(snapshot, rendered.value)
        if isinstance(coverage, Err):
            return coverage
        records: Result[tuple[tuple[VaultRelativePath, bytes], ...]] = ok(())
        if snapshot.note_id is None or not _materialization_complete(prior, snapshot, rendered.value):
            records = build_materialization_records(snapshot, rendered.value, self._parser)
        if isinstance(records, Err):
            return records
        return stage_compilation(
            snapshot,
            rendered.value,
            coverage.value,
            self._cache,
            decisions=decisions,
            inference=inference,
            synthetic=synthetic,
            prior_outputs=prior.by_slot,
            lineage_records=records.value,
        )


__all__ = ["CompilerService"]
