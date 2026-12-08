from __future__ import annotations

import ast
import dataclasses
import inspect
from pathlib import Path

from knot_base.application.workflow import apply_reviewed
from knot_base.bootstrap import (
    ApplyBundle,
    ReadAnalysisBundle,
    ReviewBundle,
    compose_apply,
    compose_read_analysis,
    compose_review,
)

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "knot_base"

ALLOWED_WRITER_HOLDERS = {
    "knot_base.ports",
    "knot_base.bootstrap",
    "knot_base.application.workflow",
    "knot_base.adapters.change_applier",
}
ALLOWED_DERIVED_WRITERS = {
    "knot_base.adapters.derived_store",
    "knot_base.adapters.eval_store",
    "knot_base.adapters.retrieval_fts",
    "knot_base.adapters.vector_store",
    "knot_base.adapters.apply_journal",
    "knot_base.adapters.change_applier",
    "knot_base.runtime.transaction_fs",
}
WRITE_METHODS = {
    "write_text",
    "write_bytes",
    "unlink",
    "mkdir",
    "makedirs",
    "rename",
    "replace",
    "remove",
    "rmdir",
    "symlink_to",
    "touch",
    "chmod",
}
WRITE_FLAGS = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"}
DYNAMIC_CALLS = {"eval", "exec", "compile", "__import__"}
FORBIDDEN_WRITER_IMPORTS = {"ChangeApplier", "PermitVerifier", "ApplyPermit", "ApprovalGateway"}


def module_name(path: Path) -> str:
    relative = path.relative_to(ROOT / "src").with_suffix("")
    parts = list(relative.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _is_package(path: Path) -> bool:
    return path.name == "__init__.py"


def _resolve(module: str, is_package: bool, node: ast.ImportFrom) -> str:
    package = module if is_package else module.rsplit(".", 1)[0]
    if not node.level:
        return node.module or ""
    parts = package.split(".")
    keep = len(parts) - (node.level - 1)
    base = parts[:keep]
    if node.module:
        base.extend(node.module.split("."))
    return ".".join(base)


def _allowed_internal(module: str) -> tuple[str, ...]:
    if module.startswith("knot_base.domain"):
        return ("knot_base.domain",)
    if module == "knot_base.ports":
        return ("knot_base.domain",)
    if module.startswith("knot_base.application"):
        return ("knot_base.domain", "knot_base.ports", "knot_base.application")
    if module.startswith("knot_base.runtime"):
        return ("knot_base.domain", "knot_base.runtime")
    if module.startswith("knot_base.adapters"):
        return (
            "knot_base.domain",
            "knot_base.ports",
            "knot_base.runtime",
            "knot_base.adapters",
        )
    if module == "knot_base.diagnostics":
        return ()
    if module == "knot_base":
        return ()
    if module in {"knot_base.cli", "knot_base.bootstrap"}:
        return (
            "knot_base.domain",
            "knot_base.ports",
            "knot_base.runtime",
            "knot_base.application",
            "knot_base.diagnostics",
            "knot_base.adapters",
            "knot_base.bootstrap",
        )
    return (
        "knot_base.domain",
        "knot_base.ports",
        "knot_base.runtime",
        "knot_base.application",
        "knot_base.diagnostics",
    )


def check_source(source: str, module: str, *, is_package: bool = False) -> list[str]:
    tree = ast.parse(source)
    violations: list[str] = []
    allowed = _allowed_internal(module)

    def add_write(problem: str) -> None:
        if module not in ALLOWED_DERIVED_WRITERS:
            violations.append(problem)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = alias.name
                if target.startswith("tests"):
                    violations.append("forbidden test import")
                if target.startswith("knot_base") and not target.startswith(allowed):
                    violations.append(f"layer violation: {module} imports {target}")
                if target == "shutil":
                    violations.append("shutil is not allowed")
        elif isinstance(node, ast.ImportFrom):
            target = _resolve(module, is_package, node)
            if target.startswith("tests"):
                violations.append("forbidden test import")
            if target.startswith("knot_base") and not target.startswith(allowed):
                violations.append(f"layer violation: {module} imports {target}")
            if target == "shutil" or target.startswith("shutil."):
                violations.append("shutil is not allowed")
            if target == "importlib":
                violations.append("dynamic import is not allowed")
            for alias in node.names:
                if alias.name in FORBIDDEN_WRITER_IMPORTS and module not in ALLOWED_WRITER_HOLDERS:
                    violations.append(f"writer capability imported outside the apply role: {alias.name}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in DYNAMIC_CALLS:
                violations.append(f"dynamic or code-executing call: {node.func.id}")
            if isinstance(node.func, ast.Attribute) and node.func.attr == "import_module":
                violations.append("dynamic import is not allowed")
            if isinstance(node.func, ast.Name) and node.func.id == "open":
                mode = None
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                    mode = node.args[1].value
                for keyword in node.keywords:
                    if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                        mode = keyword.value.value
                if isinstance(mode, str) and any(flag in mode for flag in "wax+"):
                    add_write("raw filesystem write is not allowed")
            if isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_METHODS:
                receiver = node.func.value
                if not (isinstance(receiver, ast.Attribute) and receiver.attr == "_store"):
                    add_write(f"raw filesystem write is not allowed: {node.func.attr}")
            if isinstance(node.func, ast.Attribute) and node.func.attr == "open":
                mode = None
                if len(node.args) >= 1 and isinstance(node.args[0], ast.Constant):
                    mode = node.args[0].value
                for keyword in node.keywords:
                    if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                        mode = keyword.value.value
                if isinstance(mode, str) and any(flag in mode for flag in "wax+"):
                    add_write("raw filesystem write is not allowed")
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "_issue"
                and module != "knot_base.domain.changes"
            ):
                violations.append("permit minting is restricted to the changes module")
        elif isinstance(node, ast.Attribute) and node.attr in WRITE_FLAGS:
            add_write(f"raw filesystem write flag is not allowed: {node.attr}")

    return violations


def test_package_source_respects_boundaries() -> None:
    failures: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        module = module_name(path)
        problems = check_source(
            path.read_text(encoding="utf-8"),
            module,
            is_package=_is_package(path),
        )
        if problems:
            failures[module] = problems
    assert failures == {}


def test_negative_fixtures_fail_closed() -> None:
    assert check_source("from knot_base.runtime import safe_read\n", "knot_base.ports")
    assert check_source("open('/tmp/x', 'w')\n", "knot_base.domain.records")
    assert check_source("from pathlib import Path\nPath('x').write_bytes(b'x')\n", "knot_base.runtime.doctor")
    assert check_source("from knot_base.ports import ChangeApplier\n", "knot_base.adapters.fake")
    assert check_source("__import__('os')\n", "knot_base.ports")
    assert check_source(
        "from knot_base.domain.changes import ApplyPermit\n",
        "knot_base.application.proposal_validation",
    )
    assert check_source(
        "from knot_base.domain.changes import ApplyPermit\n",
        "knot_base.adapters.review_state",
    )
    assert check_source("import tests.fakes\n", "knot_base.ports")
    assert check_source("ApplyPermit._issue(request, claim)\n", "knot_base.runtime.doctor")
    assert check_source("import os\nos.open('x', os.O_WRONLY)\n", "knot_base.runtime.doctor")


def test_bundles_do_not_leak_capabilities() -> None:
    read_fields = {item.name for item in dataclasses.fields(ReadAnalysisBundle)}
    review_fields = {item.name for item in dataclasses.fields(ReviewBundle)}
    apply_fields = {item.name for item in dataclasses.fields(ApplyBundle)}
    assert "applier" not in read_fields
    assert "verifier" not in read_fields
    assert "gateway" not in read_fields
    assert "gateway" in review_fields
    assert "applier" not in review_fields
    assert "verifier" not in review_fields
    assert "applier" in apply_fields
    assert "verifier" in apply_fields
    assert "gateway" not in apply_fields

    read_parameters = set(inspect.signature(compose_read_analysis).parameters)
    review_parameters = set(inspect.signature(compose_review).parameters)
    apply_parameters = set(inspect.signature(compose_apply).parameters)
    assert not read_parameters & {"applier", "verifier", "gateway"}
    assert not review_parameters & {"applier", "verifier"}
    assert "gateway" not in apply_parameters
    assert "session" in inspect.signature(apply_reviewed).parameters


def test_fakes_are_not_part_of_the_installed_package() -> None:
    assert not (SRC / "fakes.py").exists()
    assert "tests" not in (ROOT / "src").parts
