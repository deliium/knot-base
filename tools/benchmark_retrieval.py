#!/usr/bin/env python3
"""Reproducible offline retrieval benchmark over synthetic fixtures.

Usage:
    .venv/bin/python tools/benchmark_retrieval.py --strategies lexical,l1,l1-graph --json

No network, model weights, external services or canonical writes are used. Unavailable
strategies are reported as ``NOT TESTED`` with a reason, never as passing scores.
"""

from __future__ import annotations

import argparse
import json
import resource
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from knot_base.adapters.knowledge_graph import InMemoryKnowledgeGraph  # noqa: E402
from knot_base.adapters.knowledge_reader import KnowledgeReadSession  # noqa: E402
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser  # noqa: E402
from knot_base.adapters.retrieval_fts import FtsRetrievalIndex  # noqa: E402
from knot_base.application.context_builder import BudgetedContextBuilder  # noqa: E402
from knot_base.application.knowledge_snapshot import load_knowledge_snapshot  # noqa: E402
from knot_base.application.retrieval_metrics import summarize  # noqa: E402
from knot_base.application.retrieval_queries import RetrievalQueries  # noqa: E402
from knot_base.application.retrieval_snapshot import RetrievalSnapshot, build_retrieval_snapshot  # noqa: E402
from knot_base.domain.identity import Revision, VaultFingerprint  # noqa: E402
from knot_base.domain.results import Ok  # noqa: E402
from knot_base.domain.retrieval import RetrievalRequest  # noqa: E402
from knot_base.domain.retrieval_index import SearchOptions  # noqa: E402
from knot_base.domain.vault import InventoryRules  # noqa: E402

DEFAULT_JUDGMENTS = ROOT / "tests" / "fixtures" / "retrieval-judgments.json"
DEFAULT_FIXTURES = ROOT / "tests" / "fixtures"
STRATEGIES = ("lexical", "l1", "l1-graph", "dense")
LEXICAL_FEEDS = ("identity", "lexical", "surface", "suffix")


@dataclass(frozen=True, slots=True)
class Case:
    identifier: str
    vault: str
    query: str
    relevant: frozenset[str]
    supportive_context: tuple[str, ...]


def load_cases(path: Path) -> tuple[Case, ...]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise SystemExit("unsupported judgments schema")
    cases = []
    for item in payload["cases"]:
        cases.append(
            Case(
                identifier=str(item["id"]),
                vault=str(item["vault"]),
                query=str(item["query"]),
                relevant=frozenset(str(value) for value in item["relevant"]),
                supportive_context=tuple(str(value) for value in item.get("supportive_context", ())),
            )
        )
    return tuple(cases)


def build_view(vault: Path) -> RetrievalSnapshot:
    session = KnowledgeReadSession(vault)
    opened = session.open()
    if not isinstance(opened, Ok):
        raise SystemExit(f"cannot open fixture vault {vault.name}: {opened.error.code}")
    try:
        rules = InventoryRules()
        scanned = session.scan(rules)
        if not isinstance(scanned, Ok):
            raise SystemExit(f"cannot scan fixture vault {vault.name}: {scanned.error.code}")
        snapshot = load_knowledge_snapshot(
            scanned.value,
            session,
            ObsidianMarkdownParser(),
            session=session,
            rules=rules,
            retrieval=True,
        )
        if not isinstance(snapshot, Ok):
            raise SystemExit(f"cannot validate fixture vault {vault.name}: {snapshot.error.code}")
        view = build_retrieval_snapshot(snapshot.value)
        if not isinstance(view, Ok):
            raise SystemExit(f"cannot project fixture vault {vault.name}: {view.error.code}")
        return view.value
    finally:
        session.close()


def build_index(tmp_path: Path, view: RetrievalSnapshot, vault: Path) -> FtsRetrievalIndex:
    index = FtsRetrievalIndex(tmp_path, VaultFingerprint.for_root(vault))
    built = index.build(
        revision=view.revision,
        generation=view.generation,
        units=view.units,
        coverage=view.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in view.notes},
    )
    if not isinstance(built, Ok):
        raise SystemExit(f"index build failed: {built.error.code}")
    return index


def options_for(strategy: str, query: str) -> SearchOptions:
    if strategy == "lexical":
        return SearchOptions(query=query, limit=10, level="L0_DIRECT", feeds=LEXICAL_FEEDS, context_tokens=0)
    if strategy == "l1":
        return SearchOptions(query=query, limit=10, level="L1_STRUCTURAL", feeds=(*LEXICAL_FEEDS, "structural"))
    if strategy == "l1-graph":
        return SearchOptions(query=query, limit=10, level="L1_STRUCTURAL", graph=True)
    return SearchOptions(query=query, limit=10, level="L1_STRUCTURAL", dense="local")


def run_strategy(
    strategy: str,
    cases: tuple[Case, ...],
    views: dict[str, RetrievalSnapshot],
    indexes: dict[str, FtsRetrievalIndex],
) -> dict[str, object]:
    if strategy == "dense":
        return {"status": "NOT TESTED", "reason": "no qualified local embedding runtime in this slice"}
    rankings: list[tuple[str, ...]] = []
    judgments: list[frozenset[str]] = []
    durations: list[float] = []
    context_tokens: list[int] = []
    context_segments: list[int] = []
    duplicate_hits = 0
    context_matches = 0
    context_cases = 0
    active_feeds: set[str] = set()
    storage_bytes = 0
    for case in cases:
        view = views[case.vault]
        graph = InMemoryKnowledgeGraph(
            Revision(view.knowledge.revision.value),
            view.knowledge.confirmed_relations(),
            claims=view.knowledge.claims,
            complete=view.knowledge.complete,
        )
        engine = RetrievalQueries(view, indexes[case.vault], graph=graph, context=BudgetedContextBuilder(view))
        options = options_for(strategy, case.query)
        request = RetrievalRequest(query=case.query, limit=10, at=view.revision, level=options.level)
        # One warmup, then five measured repetitions.
        engine.search(request, options)
        measured: list[float] = []
        last = None
        for _ in range(5):
            started = time.perf_counter()
            outcome = engine.search(request, options)
            measured.append((time.perf_counter() - started) * 1000)
            last = outcome
        if not isinstance(last, Ok):
            raise SystemExit(f"{strategy}/{case.identifier} failed: {last.error.code}")
        state = last.value
        durations.extend(measured)
        rankings.append(tuple(hit.candidate.note_id.value for hit in state.hits))
        judgments.append(case.relevant)
        active_feeds.update(state.feeds)
        identities = [
            (hit.candidate.note_id.value, hit.candidate.span.start_byte, hit.candidate.span.end_byte)
            for hit in state.hits
        ]
        duplicate_hits += len(identities) - len(set(identities))
        if state.context is not None:
            context_tokens.append(state.context.bundle.used_tokens)
            context_segments.append(len(state.context.records))
            if case.supportive_context:
                context_cases += 1
                if all(label in state.context.rendered for label in case.supportive_context):
                    context_matches += 1
        storage_bytes = max(storage_bytes, indexes[case.vault].index_path.stat().st_size)
    report = summarize(tuple(rankings), tuple(judgments))
    ordered = sorted(durations)
    p95 = ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]
    return {
        "status": "measured",
        "cases": report.cases,
        "recall_1": report.recall_1,
        "recall_5": report.recall_5,
        "recall_10": report.recall_10,
        "mrr_10": report.mrr_10,
        "false_evidence_rate": report.false_evidence_rate,
        "context_cases": context_cases,
        "context_support_hits": context_matches,
        "context_tokens_mean": (sum(context_tokens) / len(context_tokens)) if context_tokens else 0,
        "context_segments_mean": (sum(context_segments) / len(context_segments)) if context_segments else 0,
        "duplicate_hits": duplicate_hits,
        "storage_bytes": storage_bytes,
        "rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "generative_calls": 0,
        "local_embedding_calls": 0,
        "latency_ms": {
            "samples": len(durations),
            "median": statistics.median(durations),
            "p95": p95,
        },
        "active_feeds": sorted(active_feeds),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline retrieval benchmark")
    parser.add_argument("--fixtures-root", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--judgments", type=Path, default=DEFAULT_JUDGMENTS)
    parser.add_argument("--strategies", default="lexical,l1,l1-graph")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    requested = tuple(part.strip() for part in args.strategies.split(",") if part.strip())
    if any(strategy not in STRATEGIES for strategy in requested):
        parser.error("unknown strategy")
    cases = load_cases(args.judgments)
    vault_names = sorted({case.vault for case in cases})
    views: dict[str, RetrievalSnapshot] = {}
    indexes: dict[str, FtsRetrievalIndex] = {}
    with tempfile.TemporaryDirectory(prefix="kb-benchmark-") as temp:
        for name in vault_names:
            vault = args.fixtures_root / name
            view = build_view(vault.resolve())
            views[name] = view
            indexes[name] = build_index(Path(temp), view, vault)
        results = {
            strategy: run_strategy(
                strategy,
                tuple(case for case in cases if case.vault in views),
                views,
                indexes,
            )
            for strategy in requested
        }
    payload = {
        "schema_version": 1,
        "status": "measured",
        "judgments": str(args.judgments.name),
        "fixtures": vault_names,
        "strategies": results,
        "notes": "Synthetic corpus; scores describe these fixtures only.",
    }
    if args.json:
        print(json.dumps(payload, sort_keys=True, indent=2))
    else:
        for name, report in results.items():
            print(f"{name}: {json.dumps(report, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
