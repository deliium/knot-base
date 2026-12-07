from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run_mypy(source: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    target = tmp_path / "snippet.py"
    target.write_text(source, encoding="utf-8")
    env = dict(os.environ)
    env["MYPYPATH"] = str(ROOT / "src")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            "--strict",
            "--no-error-summary",
            "--cache-dir",
            str(tmp_path / "mypy-cache"),
            str(target),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def test_source_id_cannot_be_passed_as_note_id(tmp_path: Path) -> None:
    negative = (
        "from knot_base.domain.identity import NoteId, SourceId\n"
        "def want_note(value: NoteId) -> None:\n"
        "    return None\n"
        "want_note(SourceId('source-1'))\n"
    )
    completed = run_mypy(negative, tmp_path)
    assert completed.returncode != 0
    assert "arg-type" in completed.stdout or "incompatible type" in completed.stdout.lower()

    positive = (
        "from knot_base.domain.identity import NoteId, SourceId\n"
        "def want_note(value: NoteId) -> None:\n"
        "    return None\n"
        "def want_source(value: SourceId) -> None:\n"
        "    return None\n"
        "want_note(NoteId.parse('65f2f872-b9f1-4e31-81d1-51328562b089'))\n"
        "want_source(SourceId('source-1'))\n"
    )
    completed = run_mypy(positive, tmp_path)
    assert completed.returncode == 0, completed.stdout


def test_structural_node_id_cannot_be_passed_as_note_id(tmp_path: Path) -> None:
    negative = (
        "from knot_base.domain.identity import NoteId, StructuralNodeId\n"
        "def want_note(value: NoteId) -> None:\n"
        "    return None\n"
        "want_note(StructuralNodeId('derived-node-1'))\n"
    )
    completed = run_mypy(negative, tmp_path)
    assert completed.returncode != 0
    assert "arg-type" in completed.stdout or "incompatible type" in completed.stdout.lower()

    positive = (
        "from knot_base.domain.identity import NoteId, StructuralNodeId\n"
        "def want_note(value: NoteId) -> None:\n"
        "    return None\n"
        "def want_node(value: StructuralNodeId) -> None:\n"
        "    return None\n"
        "want_note(NoteId.parse('65f2f872-b9f1-4e31-81d1-51328562b089'))\n"
        "want_node(StructuralNodeId('derived-node-1'))\n"
    )
    completed = run_mypy(positive, tmp_path)
    assert completed.returncode == 0, completed.stdout


def test_test_fakes_type_check_without_adapters() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "mypy", "--strict", "--no-error-summary", "tests/fakes.py"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout
