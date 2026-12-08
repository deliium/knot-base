from __future__ import annotations

import uuid

from knot_base.domain.eval_receipt import (
    ArmResultV1,
    BuildIdentityV1,
    RunReceiptV1,
    compare_receipts,
    decode_receipt,
    encode_receipt,
    markdown_report,
)


def _receipt(**overrides: object) -> RunReceiptV1:
    values: dict[str, object] = {
        "schema_version": 1,
        "run_id": str(uuid.UUID(int=1, version=4)),
        "corpus_id": "kb-eval-v1",
        "revision": "r1",
        "subset": "smoke",
        "suite": "baseline",
        "manifest_sha256": "1" * 64,
        "public_sha256": "2" * 64,
        "judgment_sha256": "3" * 64,
        "build": BuildIdentityV1("source", "0.1.0", "0" * 40, "4" * 64, False),
        "settings_digest": "5" * 64,
        "hardware": {"machine": "x86_64"},
        "network": "offline",
        "arms": (
            ArmResultV1("native-lexical", "EVALUATED", "", {"recall_5": 0.5}, {"p50_latency_ms": 1.0}),
            ArmResultV1("A", "NOT TESTED", "no dense model"),
        ),
        "outcome": "PASS",
        "checksums": {"report": "6" * 64},
    }
    values.update(overrides)
    return RunReceiptV1(**values)  # type: ignore[arg-type]


def test_receipt_round_trips_and_renders() -> None:
    receipt = _receipt()
    decoded = decode_receipt(__import__("json").loads(encode_receipt(receipt)))
    assert decoded == receipt
    rendered = markdown_report(receipt)
    assert "native-lexical" in rendered
    assert "NOT TESTED" in rendered


def test_comparison_refuses_incompatible_receipts() -> None:
    base = _receipt()
    candidate = _receipt(corpus_id="other", run_id=str(uuid.UUID(int=2, version=4)))
    result = compare_receipts(base, candidate)
    assert result["comparable"] is False
    assert "corpus_id" in result["mismatches"]
    assert result["deltas"] == {}


def test_comparison_reports_zero_delta_for_identical_runs() -> None:
    base = _receipt()
    candidate = _receipt(run_id=str(uuid.UUID(int=3, version=4)))
    result = compare_receipts(base, candidate)
    assert result["comparable"] is True
    deltas = result["deltas"]
    assert isinstance(deltas, dict)
    assert deltas["native-lexical"]["recall_5"] == 0.0


def test_invalid_run_id_and_unknown_status_fail_closed() -> None:
    try:
        _receipt(run_id="not-a-uuid")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid run id accepted")
    try:
        ArmResultV1("x", "UNKNOWN", "")
    except ValueError:
        pass
    else:
        raise AssertionError("unknown arm status accepted")
