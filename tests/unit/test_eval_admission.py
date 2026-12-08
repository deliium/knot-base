from __future__ import annotations

from knot_base.application.eval_admission import CandidateRecord, assess_candidate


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
