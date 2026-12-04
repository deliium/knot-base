from __future__ import annotations

import hashlib
from pathlib import Path

from tests.conftest import file_hashes
from tests.fakes import (
    FakeChangeApplier,
    FakeDocumentParser,
    FakeGraphRepository,
    FakePermitVerifier,
    FakeProposalStore,
    FakeReviewGateway,
)

from knot_base.application.workflow import apply_reviewed
from knot_base.domain.changes import (
    ChangeSet,
    CheckoutBinding,
    Create,
    EvidenceMapping,
    ReviewDecision,
    TrustedSession,
    changeset_digest,
    permission_scope,
)
from knot_base.domain.identity import (
    BlobKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    SourceId,
    VaultFingerprint,
    VaultRelativePath,
)
from knot_base.domain.records import (
    BlobRef,
    Block,
    ByteSpan,
    EvidenceRef,
    GraphBatch,
    ParsedDocument,
    SectionLabel,
    SourceRef,
)
from knot_base.domain.results import Err, Issue, Ok

NOTE_ID = NoteId.parse("65f2f872-b9f1-4e31-81d1-51328562b089")
SOURCE_BYTES = b"# Evidence\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
COMPILED_BYTES = b"---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n# Evidence\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
GIT_HEAD = "d2137a6" + "0" * 33


def build_flow(source_file: Path):  # type: ignore[no-untyped-def]
    digest = ContentHash.of_bytes(SOURCE_BYTES)
    source_ref = SourceRef(SourceId("source-1"), digest, "text/markdown", len(SOURCE_BYTES))
    evidence = EvidenceRef(SourceId("source-1"), digest, ByteSpan(0, 9))
    parsed = ParsedDocument(
        source=source_ref,
        blocks=(Block("heading", "# Evidence", evidence),),
        attachments=(),
        issues=(),
        parser_version="fake-1",
    )
    parser = FakeDocumentParser({digest.value: parsed})
    blob = BlobRef(BlobKey("blob-1"), ContentHash.of_bytes(COMPILED_BYTES), len(COMPILED_BYTES))
    change = ChangeSet(
        schema_version=1,
        proposal_id=ProposalId("proposal-1"),
        revision_number=1,
        base_revision=Revision("base-revision"),
        git_head=GIT_HEAD,
        policy_digest=ContentHash.of_bytes(b"policy"),
        operations=(
            Create(
                artifact="note",
                target=VaultRelativePath("Notes/Compiled.md"),
                blob=blob,
                note_id=NOTE_ID,
            ),
        ),
        evidence_mappings=(
            EvidenceMapping(
                evidence=evidence,
                output_path=VaultRelativePath("Notes/Compiled.md"),
                output_locator=ByteSpan(0, 10),
                disposition="preserved",
            ),
        ),
    )
    store = FakeProposalStore()
    version_result = store.save_draft(change)
    assert isinstance(version_result, Ok)
    version = version_result.value
    gateway = FakeReviewGateway()
    verifier = FakePermitVerifier(gateway)
    checkout = CheckoutBinding(VaultFingerprint.for_root(source_file.parent), 11, 12)
    applier = FakeChangeApplier(checkout, verifier, {"blob-1": COMPILED_BYTES})
    session = TrustedSession(checkout, "operator-session")
    return change, version, store, gateway, verifier, applier, session, parser, source_ref, evidence


def approve(change: ChangeSet, version, gateway, checkout, session) -> None:  # type: ignore[no-untyped-def]
    gateway.record(
        ReviewDecision(
            approved=True,
            version=version,
            change_digest=changeset_digest(change),
            permission_scope=permission_scope(change),
            checkout=checkout,
            session_challenge=session.session_challenge,
            reviewer="operator",
        )
    )


def test_source_to_approval_to_index_flow_preserves_original(tmp_path: Path) -> None:
    source_file = tmp_path / "source.md"
    source_file.write_bytes(SOURCE_BYTES)
    before = hashlib.sha256(source_file.read_bytes()).hexdigest()
    change, version, store, gateway, verifier, applier, session, parser, source_ref, _ = build_flow(source_file)

    parsed = parser.parse(source_ref, SOURCE_BYTES)
    assert isinstance(parsed, Ok)
    assert applier.state == {}

    refused = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=session)
    assert isinstance(refused, Err)
    assert refused.error.code == "APPROVAL_REQUIRED"

    gateway.record(
        ReviewDecision(
            approved=False,
            version=version,
            change_digest=version.digest,
            permission_scope=permission_scope(change),
            checkout=applier.checkout,
            session_challenge=session.session_challenge,
            reviewer="operator",
        )
    )
    rejected = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=session)
    assert isinstance(rejected, Err)
    assert rejected.error.code == "APPROVAL_INVALID"
    assert applier.state == {}

    approve(change, version, gateway, applier.checkout, session)
    result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=session)
    assert isinstance(result, Ok)
    assert result.value.status == "applied"
    assert applier.state == {"Notes/Compiled.md": COMPILED_BYTES}

    graph = FakeGraphRepository()
    assert graph.batches == []
    graph.replace_derived(GraphBatch(revision=result.value.resulting_revision, edges=()))
    assert len(graph.batches) == 1
    assert graph.batches[0].revision == result.value.resulting_revision

    assert hashlib.sha256(source_file.read_bytes()).hexdigest() == before


def test_stale_proposal_is_rejected_before_apply(tmp_path: Path) -> None:
    source_file = tmp_path / "source.md"
    source_file.write_bytes(SOURCE_BYTES)
    change, _, store, gateway, verifier, applier, session, _, _, _ = build_flow(source_file)
    stale = ChangeSet(
        schema_version=1,
        proposal_id=change.proposal_id,
        revision_number=change.revision_number,
        base_revision=Revision("new-base-revision"),
        git_head=change.git_head,
        policy_digest=change.policy_digest,
        operations=change.operations,
        evidence_mappings=change.evidence_mappings,
    )
    store.changes[(str(change.proposal_id), change.revision_number)] = stale
    approve(change, version := change_version(store, change), gateway, applier.checkout, session)
    result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=session)
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_INVALID"
    assert applier.state == {}


def change_version(store, change):  # type: ignore[no-untyped-def]
    from knot_base.domain.changes import ProposalVersion

    return ProposalVersion(change.proposal_id, change.revision_number, changeset_digest(change))


def test_adapters_have_no_io_write_route(tmp_path: Path) -> None:
    source_file = tmp_path / "source.md"
    source_file.write_bytes(SOURCE_BYTES)
    _, _, _, _, _, applier, _, parser, _, _ = build_flow(source_file)
    for adapter in (parser, applier):
        assert not hasattr(adapter, "write")
        assert not hasattr(adapter, "write_text")
    assert isinstance(applier.state, dict)


def test_rich_specimen_flow_preserves_attachment_table_diagram_and_citation(
    fixture_vault: Path,
) -> None:
    atlas = fixture_vault / "Atlas.md"
    content = atlas.read_bytes()
    before = file_hashes(fixture_vault)
    digest = ContentHash.of_bytes(content)
    blob = BlobRef(BlobKey("blob-rich"), digest, len(content))
    new_note = NoteId.parse("22222222-2222-4222-8222-222222222222")
    change = ChangeSet(
        schema_version=1,
        proposal_id=ProposalId("proposal-rich"),
        revision_number=1,
        base_revision=Revision("fixture-base"),
        git_head=GIT_HEAD,
        policy_digest=ContentHash.of_bytes(b"fixture-policy"),
        operations=(
            Create(
                artifact="note",
                target=VaultRelativePath("Topics/Split.md"),
                blob=blob,
                note_id=new_note,
            ),
        ),
        evidence_mappings=tuple(
            EvidenceMapping(
                evidence=EvidenceRef(SourceId("src-0001"), digest, SectionLabel(label)),
                output_path=VaultRelativePath("Topics/Split.md"),
                output_locator=SectionLabel(label),
                disposition="preserved",
            )
            for label in ("table", "image-embed", "mermaid", "citation", "block-formula")
        ),
    )
    store = FakeProposalStore()
    version_result = store.save_draft(change)
    assert isinstance(version_result, Ok)
    gateway = FakeReviewGateway()
    checkout = CheckoutBinding(VaultFingerprint.for_root(fixture_vault), 1, 2)
    verifier = FakePermitVerifier(gateway)
    applier = FakeChangeApplier(checkout, verifier, {"blob-rich": content})
    session = TrustedSession(checkout, "rich-session")
    gateway.record(
        ReviewDecision(
            approved=True,
            version=version_result.value,
            change_digest=version_result.value.digest,
            permission_scope=permission_scope(change),
            checkout=checkout,
            session_challenge=session.session_challenge,
            reviewer="operator",
        )
    )
    result = apply_reviewed(
        version_result.value,
        proposals=store,
        verifier=verifier,
        applier=applier,
        session=session,
    )
    assert isinstance(result, Ok)
    assert applier.state == {"Topics/Split.md": content}
    assert file_hashes(fixture_vault) == before


def test_legacy_fixtures_map_to_fake_issue_codes() -> None:
    legacy = Path(__file__).parents[1] / "fixtures" / "legacy"

    def issues_for(path: Path) -> list[Issue]:
        text = path.read_text(encoding="utf-8")
        if "id:" not in text:
            return [Issue("IDENTITY_MISSING", "blocking", path.name)]
        identifier = next(line.split(":", 1)[1].strip() for line in text.splitlines() if line.startswith("id:"))
        if len(identifier) != 36:
            return [Issue("IDENTITY_NON_UUID", "blocking", path.name)]
        return []

    assert issues_for(legacy / "MissingId.md")[0].code == "IDENTITY_MISSING"
    assert issues_for(legacy / "NonUuid.md")[0].code == "IDENTITY_NON_UUID"
    duplicates = {
        line.split(":", 1)[1].strip()
        for name in ("DuplicateA.md", "DuplicateB.md")
        for line in (legacy / name).read_text(encoding="utf-8").splitlines()
        if line.startswith("id:")
    }
    assert len(duplicates) == 1
