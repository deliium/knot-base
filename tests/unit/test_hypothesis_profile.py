"""The property-test profile must be deterministic and must not persist examples."""

from __future__ import annotations

from hypothesis import settings


def test_hypothesis_profile_is_deterministic() -> None:
    assert settings.default.derandomize is True
    assert settings.default.database is None
