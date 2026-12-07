from __future__ import annotations

import pytest

from knot_base.domain.search_tokens import (
    MAX_QUERY_BYTES,
    fold,
    match_expression,
    query_terms,
    ru_stems,
    surface_symbols,
    surface_token,
    tokenize,
)


def test_fold_is_nfc_casefold_and_yo_insensitive() -> None:
    assert fold("Ёлка") == "елка"
    assert fold("E\u0301") == "é"


def test_tokenize_extracts_letters_digits_and_drops_punctuation() -> None:
    assert tokenize("Архивами, C++ FooBar::read_value 42") == (
        "архивами",
        "c",
        "foobar",
        "read",
        "value",
        "42",
    )


def test_query_terms_enforces_bounds() -> None:
    with pytest.raises(ValueError):
        query_terms(" ".join(f"term{index}" for index in range(40)))
    with pytest.raises(ValueError):
        query_terms("x" * (MAX_QUERY_BYTES + 1))


def test_russian_suffix_channel_is_bounded_and_never_invents_short_stems() -> None:
    assert ru_stems("архивами") == ("архивами", "архив")
    assert ru_stems("оси") == ("оси",)
    assert ru_stems("engineer") == ("engineer",)


def test_surface_symbols_preserve_exact_identifiers_and_paths() -> None:
    assert surface_symbols("Use C++ with FooBar::read_value in notes/atlas.md") == (
        "C++",
        "FooBar::read_value",
        "notes/atlas.md",
    )
    assert surface_symbols("plain words only") == ()


def test_surface_token_is_ascii_and_stable() -> None:
    assert surface_token("C++").isascii()
    assert surface_token("C++") == surface_token("C++")
    assert surface_token("C++") != surface_token("C")


def test_match_expression_quotes_every_term() -> None:
    assert match_expression(("a", "b")) == '"a" OR "b"'
    assert match_expression(()) == ""


def test_tokenize_rejects_non_text_and_oversized_input() -> None:
    with pytest.raises(ValueError):
        tokenize(42)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        tokenize("x" * (70 * 1024))
