from __future__ import annotations

import threading
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.source_store import LocalSourceStore
from knot_base.domain.identity import ContentHash
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Err, Ok

MARKDOWN = b"# Title\n\nBody\n"
TEXT = b"plain text\n"


def store(tmp_path: Path) -> LocalSourceStore:
    return LocalSourceStore(DerivedStore(tmp_path / "data"))


def test_stage_is_idempotent(tmp_path: Path) -> None:
    value = store(tmp_path)
    first = value.stage_local(MARKDOWN, "text/markdown")
    second = value.stage_local(MARKDOWN, "text/markdown")
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value == second.value
    blobs = list((tmp_path / "data" / "sources" / "blobs").iterdir())
    assert len(blobs) == 1


def test_same_bytes_different_media_have_distinct_ids(tmp_path: Path) -> None:
    value = store(tmp_path)
    markdown = value.stage_local(MARKDOWN, "text/markdown")
    text = value.stage_local(MARKDOWN, "text/plain")
    assert isinstance(markdown, Ok) and isinstance(text, Ok)
    assert markdown.value.id != text.value.id
    assert markdown.value.content_hash == text.value.content_hash
    blobs = list((tmp_path / "data" / "sources" / "blobs").iterdir())
    assert len(blobs) == 1


def test_read_returns_exact_bytes(tmp_path: Path) -> None:
    value = store(tmp_path)
    result = value.stage_local(MARKDOWN, "text/markdown")
    assert isinstance(result, Ok)
    read = value.read(result.value, 1024)
    assert isinstance(read, Ok)
    assert read.value == MARKDOWN


def test_tampered_blob_is_rejected(tmp_path: Path) -> None:
    value = store(tmp_path)
    result = value.stage_local(MARKDOWN, "text/markdown")
    assert isinstance(result, Ok)
    blob = tmp_path / "data" / "sources" / "blobs" / result.value.content_hash.value
    blob.write_bytes(b"tampered")
    read = value.read(result.value, 1024)
    assert isinstance(read, Err)
    assert read.error.code == "IO_FAILURE"


def test_invalid_inputs_are_rejected_before_staging(tmp_path: Path) -> None:
    value = store(tmp_path)
    assert isinstance(value.stage_local(b"nul\x00byte", "text/plain"), Err)
    assert isinstance(value.stage_local(b"\xff\xfe", "text/plain"), Err)
    assert isinstance(value.stage_local(b"not a pdf", "application/pdf"), Err)
    assert isinstance(value.stage_local(b"x", "application/x-unknown"), Err)


def test_pdf_and_docx_are_unavailable(tmp_path: Path) -> None:
    value = store(tmp_path)
    pdf = value.stage_local(b"%PDF-1.7\n", "application/pdf")
    docx = value.stage_local(
        b"PK\x03\x04rest",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert isinstance(pdf, Err) and pdf.error.code == "UNAVAILABLE"
    assert isinstance(docx, Err) and docx.error.code == "UNAVAILABLE"


def test_read_rejects_a_mismatched_ref(tmp_path: Path) -> None:
    value = store(tmp_path)
    result = value.stage_local(MARKDOWN, "text/markdown")
    assert isinstance(result, Ok)
    wrong = SourceRef(result.value.id, ContentHash("a" * 64), "text/markdown", len(MARKDOWN))
    assert isinstance(value.read(wrong, 1024), Err)


def test_concurrent_staging_is_idempotent(tmp_path: Path) -> None:
    value = store(tmp_path)
    results: list[object] = []

    def stage() -> None:
        results.append(value.stage_local(MARKDOWN, "text/markdown"))

    threads = [threading.Thread(target=stage) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    ids = {result.value.id for result in results if isinstance(result, Ok)}
    assert len(ids) == 1
    assert len(list((tmp_path / "data" / "sources" / "blobs").iterdir())) == 1


def test_store_is_outside_the_vault(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    value = store(tmp_path)
    assert isinstance(value.stage_local(TEXT, "text/plain"), Ok)
    assert not any(vault.iterdir())
