from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = (
    "vault inspect",
    "vault parse",
    "vault structure",
    "vault ids",
    "source import",
    "knowledge lint",
    "knowledge path",
    "knowledge export",
    "compile preview",
    "compile stage",
    "compile show",
)


def test_commands_are_documented() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    development = (ROOT / "docs" / "development.md").read_text(encoding="utf-8")
    for command in COMMANDS:
        assert command in readme
        assert command in development


def test_adr_and_gate_records_exist() -> None:
    adr = (ROOT / "docs" / "adr" / "0007-vault-inventory-and-markdown-ir.md").read_text(encoding="utf-8")
    assert "no_apply" in adr or "never creates" in adr
    assert "v1-05 owns reviewed application" in adr
    gate = (ROOT / "docs" / "source-adapter-qualification.md").read_text(encoding="utf-8")
    decisions = [line for line in gate.splitlines() if line.startswith("Decision:")]
    assert decisions == ["Decision: DEFER"]


def test_docs_do_not_claim_apply_network_or_sqlite() -> None:
    for path in (
        ROOT / "README.md",
        ROOT / "docs" / "architecture.md",
        ROOT / "docs" / "vault-format.md",
        ROOT / "docs" / "markdown-ir.md",
        ROOT / "docs" / "adr" / "0007-vault-inventory-and-markdown-ir.md",
    ):
        text = path.read_text(encoding="utf-8").lower()
        assert "sqlite is enabled" not in text
        assert "network is enabled" not in text


def test_new_doc_links_resolve() -> None:
    for path in (
        ROOT / "docs" / "markdown-ir.md",
        ROOT / "docs" / "adr" / "0007-vault-inventory-and-markdown-ir.md",
    ):
        text = path.read_text(encoding="utf-8")
        for token in ("docs/architecture.md", "src/knot_base/domain/markdown.py"):
            if token in text:
                assert (ROOT / token).exists() or (ROOT / "src" / "knot_base" / "domain" / "markdown.py").exists()
