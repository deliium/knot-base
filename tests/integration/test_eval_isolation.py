from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from knot_base.adapters.eval_corpus import (
    check_bundle_isolation,
    load_corpus,
    load_judgments,
)
from knot_base.bootstrap import _revalidate_bundle
from knot_base.domain.evaluation import CorpusFile, VerifiedCorpus, canonical_json_bytes, sha256_hex
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.results import Err, Ok
from knot_base.runtime.paths import XdgPaths
from knot_base.runtime.safe_read import open_root, read_regular

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "evaluation" / "v1"
CORPUS_ID = "kb-eval-v1"


def _paths(root: Path) -> XdgPaths:
    return XdgPaths(
        config=root / "config",
        cache=root / "cache",
        data=root / "data",
        state=root / "state",
        runtime=None,
    )


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_app_roots_inside_or_around_bundle_are_rejected(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    inside = _paths(bundle / "xdg")
    result = check_bundle_isolation(inside, bundle)
    assert isinstance(result, Err) and result.error.code == "UNSAFE_PATH"

    containing_bundle = tmp_path / "cache" / "bundle"
    containing_bundle.mkdir(parents=True)
    around = _paths(tmp_path)
    containing = check_bundle_isolation(around, containing_bundle)
    assert isinstance(containing, Err) and containing.error.code == "UNSAFE_PATH"

    (bundle / "cache").mkdir()
    alias = tmp_path / "xdg-cache"
    alias.symlink_to(bundle / "cache", target_is_directory=True)
    through_alias = check_bundle_isolation(
        XdgPaths(
            config=tmp_path / "config",
            cache=alias,
            data=tmp_path / "data",
            state=tmp_path / "state",
            runtime=None,
        ),
        bundle,
    )
    assert isinstance(through_alias, Err) and through_alias.error.code == "UNSAFE_PATH"


def test_separated_roots_are_accepted(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    separated = _paths(tmp_path / "xdg")
    result = check_bundle_isolation(separated, bundle)
    assert isinstance(result, Ok)


def test_loading_leaves_fixture_bytes_unchanged() -> None:
    before = _tree_hashes(FIXTURE)
    loaded = load_corpus(CORPUS_ID, FIXTURE, "smoke")
    assert isinstance(loaded, Ok)
    judgments = load_judgments(loaded.value)
    assert isinstance(judgments, Ok)
    assert _tree_hashes(FIXTURE) == before


def test_worker_projection_excludes_judgment_canary() -> None:
    canary = "GOLD-CANARY-6f0c"
    query = canonical_json_bytes(
        {
            "schema_version": 1,
            "queries": [
                {
                    "query_id": "q1",
                    "text": "public question",
                    "language": "en",
                    "subset": "smoke",
                    "tags": [],
                    "family_id": "f1",
                }
            ],
        }
    )
    labels = canonical_json_bytes(
        {
            "schema_version": 1,
            "judgments": [
                {
                    "query_id": "q1",
                    "expected": "abstain",
                    "atoms": [],
                    "evidence_groups": [],
                    "relation_paths": [],
                    "reason": canary,
                }
            ],
        }
    )
    corpus = VerifiedCorpus(
        corpus_id=CORPUS_ID,
        revision="r1",
        subset="smoke",
        manifest_sha256="0" * 64,
        public_sha256="1" * 64,
        judgment_sha256="2" * 64,
        public_files=(CorpusFile("query", "queries-smoke.json", "smoke", sha256_hex(query), query),),
        judgment_files=(CorpusFile("judgment", "judgments-smoke.json", "smoke", sha256_hex(labels), labels),),
    )
    worker_paths = {item.relative_path for item in corpus.worker_files()}
    worker_bytes = b"".join(item.data for item in corpus.worker_files())
    assert "judgments-smoke.json" not in worker_paths
    assert canary.encode() not in worker_bytes
    assert canary not in repr(corpus.worker_files())


def test_symlinked_corpus_file_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "real.md").write_bytes(b"# real\n")
    (root / "link.md").symlink_to(root / "real.md")
    with open_root(root) as descriptor:
        linked = read_regular(descriptor, VaultRelativePath("link.md"), limit=1024)
        regular = read_regular(descriptor, VaultRelativePath("real.md"), limit=1024)
    assert isinstance(linked, Err) and linked.error.code == "UNSAFE_PATH"
    assert isinstance(regular, Ok)


def test_hardlinked_corpus_file_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "real.md").write_bytes(b"# real\n")
    os.link(root / "real.md", root / "hard.md")
    with open_root(root) as descriptor:
        hard = read_regular(descriptor, VaultRelativePath("hard.md"), limit=1024)
    assert isinstance(hard, Err) and hard.error.code == "UNSAFE_PATH"


def test_post_run_revalidation_rejects_a_mutated_bundle(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    shutil.copytree(FIXTURE, bundle)
    loaded = load_corpus(CORPUS_ID, bundle, "smoke")
    assert isinstance(loaded, Ok)
    verified = loaded.value
    arguments = {
        "expected_manifest": verified.manifest_sha256,
        "expected_public": verified.public_sha256,
        "expected_judgment": verified.judgment_sha256,
    }
    assert isinstance(_revalidate_bundle(bundle, CORPUS_ID, "smoke", **arguments), Ok)

    note = next(iter(bundle.glob("vault/smoke/*.md")))
    note.write_bytes(note.read_bytes() + b"\n")
    stale = _revalidate_bundle(bundle, CORPUS_ID, "smoke", **arguments)
    assert isinstance(stale, Err) and stale.error.code == "STALE_REVISION"
