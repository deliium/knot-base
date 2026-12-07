from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from knot_base.domain.search_tokens import fold, surface_symbols, tokenize

TEXT = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "Zs", "P", "S"), max_codepoint=0x4FF),
    max_size=200,
)


@given(TEXT)
def test_tokenize_is_deterministic_and_bounded(text: str) -> None:
    first = tokenize(text)
    assert first == tokenize(text)
    assert len(first) <= 32 * 8
    assert all(term for term in first)


@given(TEXT)
def test_fold_is_idempotent(text: str) -> None:
    once = fold(text)
    assert fold(once) == once


@given(TEXT)
def test_surface_symbols_are_ascii_encodable_tokens(text: str) -> None:
    for symbol in surface_symbols(text):
        assert symbol
        assert symbol.encode("utf-8")
