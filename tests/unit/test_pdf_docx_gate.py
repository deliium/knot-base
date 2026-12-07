from __future__ import annotations

from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.importers import UnsupportedDocumentImporter, default_registry
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.source_store import LocalSourceStore
from knot_base.domain.identity import ContentHash, SourceId
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Err

ROOT = Path(__file__).resolve().parents[2]
QUALIFICATION = ROOT / "docs" / "source-adapter-qualification.md"


def decision() -> str:
    lines = [line for line in QUALIFICATION.read_text(encoding="utf-8").splitlines() if line.startswith("Decision:")]
    assert len(lines) == 1
    return lines[0]


def test_qualification_records_a_single_decision() -> None:
    assert decision() in {"Decision: DEFER", "Decision: ADOPT Docling", "Decision: ADOPT MarkItDown"}


def test_unqualified_pdf_and_docx_are_refused(tmp_path: Path) -> None:
    if decision() != "Decision: DEFER":
        return
    pdf = b"%PDF-1.7\n"
    docx = b"PK\x03\x04rest"
    parser = ObsidianMarkdownParser()
    for media_type, raw in (
        ("application/pdf", pdf),
        ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", docx),
    ):
        content_hash = ContentHash.of_bytes(raw)
        ref = SourceRef(SourceId("src-test"), content_hash, media_type, len(raw))
        imported = default_registry(parser).import_source(ref, raw)
        assert isinstance(imported, Err)
        assert imported.error.code == "UNAVAILABLE"
        assert not hasattr(imported, "value")

        store = LocalSourceStore(DerivedStore(tmp_path / media_type.replace("/", "-")))
        staged = store.stage_local(raw, media_type)
        assert isinstance(staged, Err)
        assert staged.error.code == "UNAVAILABLE"
        assert not list((tmp_path / media_type.replace("/", "-")).rglob("*.*"))


def test_unsupported_importer_produces_no_document() -> None:
    importer = UnsupportedDocumentImporter("qualification_deferred")
    result = importer.import_source(None, b"anything")  # type: ignore[arg-type]
    assert isinstance(result, Err)
    assert result.error.code == "UNAVAILABLE"
