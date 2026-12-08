from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from knot_base.domain.portable_cache import AssetFingerprint, PortableCacheInputsV1

_HEX = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
_SETTINGS = st.lists(
    st.sampled_from(
        [
            ("dense", "off"),
            ("dense", "local"),
            ("graph", "off"),
            ("include_obsidian", "true"),
            ("include_obsidian", "false"),
            ("tokenizer", "unicode61"),
        ]
    ),
    max_size=4,
    unique_by=lambda item: item[0],
)


@st.composite
def _inputs(draw):
    assets = draw(
        st.lists(
            st.builds(AssetFingerprint, path_hash=_HEX, content_sha256=_HEX),
            max_size=4,
            unique_by=lambda item: item.path_hash,
        )
    )
    return PortableCacheInputsV1(
        source_hash=draw(_HEX),
        assets=tuple(assets),
        parser_version=draw(st.sampled_from(["markdown-v1", "markdown-v2"])),
        settings=tuple(draw(_SETTINGS)),
        scope_id=draw(_HEX),
    )


@given(_inputs())
def test_key_is_deterministic_and_canonical(inputs: PortableCacheInputsV1) -> None:
    again = PortableCacheInputsV1(
        source_hash=inputs.source_hash,
        assets=tuple(reversed(inputs.assets)),
        parser_version=inputs.parser_version,
        settings=tuple(reversed(inputs.settings)),
        scope_id=inputs.scope_id,
    )
    assert inputs.key() == again.key()
    assert len(str(inputs.key())) == 64


@given(_inputs(), st.text(alphabet="0123456789abcdef", min_size=64, max_size=64))
def test_key_changes_with_scope(inputs: PortableCacheInputsV1, scope: str) -> None:
    if scope == inputs.scope_id:
        return
    changed = PortableCacheInputsV1(
        source_hash=inputs.source_hash,
        assets=inputs.assets,
        parser_version=inputs.parser_version,
        settings=inputs.settings,
        scope_id=scope,
    )
    assert inputs.key() != changed.key()
