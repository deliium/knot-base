from __future__ import annotations

import pytest

from knot_base.application.eval_admission import (
    CandidateRecord,
    QualityEvidence,
    assess_candidate,
    assess_quality,
    paired_bootstrap_delta,
)


def _record(**overrides: object) -> CandidateRecord:
    values: dict[str, object] = {
        "candidate_id": "qmd",
        "source_url": "https://example.invalid/qmd",
        "release": "0.0.0",
        "spdx": "MIT",
        "license_verified": True,
        "closure_verified": True,
        "maintenance_verified": True,
        "offline_ready": True,
        "measured": False,
    }
    values.update(overrides)
    return CandidateRecord(**values)  # type: ignore[arg-type]


def test_missing_licence_is_license_blocked() -> None:
    assessment = assess_candidate(_record(license_verified=False, spdx="UNKNOWN"))
    assert assessment.status == "LICENSE-BLOCKED"
    assert assessment.decision == "NO-GO"


def test_incomplete_evidence_is_deferred() -> None:
    assessment = assess_candidate(_record(closure_verified=False))
    assert assessment.status == "DEFERRED"
    assert assessment.decision == "INSUFFICIENT EVIDENCE"


def test_qualified_but_unmeasured_is_not_tested() -> None:
    assessment = assess_candidate(_record(measured=False))
    assert assessment.status == "NOT TESTED"
    assert assessment.decision == "INSUFFICIENT EVIDENCE"


def test_fully_qualified_and_measured_passes() -> None:
    assessment = assess_candidate(_record(measured=True))
    assert assessment.status == "EVALUATED"
    assert assessment.decision == "PASS"


def test_paired_bootstrap_is_seeded_and_bounded() -> None:
    base = (0.5,) * 40
    candidate = (0.6,) * 40
    first = paired_bootstrap_delta(base, candidate, seed=7, draws=200)
    second = paired_bootstrap_delta(base, candidate, seed=7, draws=200)
    assert first == second
    assert first[0] == pytest.approx(0.1)
    assert first[1] <= first[0] <= first[2]


def test_quality_gate_requires_samples_and_a_positive_lower_bound() -> None:
    insufficient = assess_quality(
        QualityEvidence("grounded", (0.5,) * 10, (0.6,) * 10, families=tuple(str(i) for i in range(10)))
    )
    assert insufficient.decision == "INSUFFICIENT EVIDENCE"
    assert "paired samples" in " ".join(insufficient.reasons)

    passing = assess_quality(
        QualityEvidence(
            "grounded",
            (0.5,) * 40,
            (0.6,) * 40,
            families=tuple(str(i) for i in range(40)),
            min_samples=30,
            min_families=10,
        )
    )
    assert passing.decision == "PASS"
    assert passing.delta_pp == pytest.approx(10.0)
    assert passing.lower_pp > 0

    regression = assess_quality(
        QualityEvidence(
            "grounded",
            (0.6,) * 40,
            (0.4,) * 40,
            families=tuple(str(i) for i in range(40)),
        )
    )
    assert regression.decision == "NO-GO"
