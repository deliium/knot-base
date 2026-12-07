# Canonical Knowledge Model, Typed Graph and Provenance

[← Vault format](vault-format.md) · [Back to README](../README.md) · [Architecture →](architecture.md)

Status: v1-03 design and implementation reference (2026-12-07).

This page defines the small canonical model that lets Knot Base keep readable Obsidian
articles while also representing facts, typed cross-note relations and their exact
provenance. Canonical truth remains Markdown and portable `.knowledge/` records. The
in-memory graph is disposable and rebuilt on every query.

## Identity and axes

- Every note has a lowercase UUIDv4 in YAML `id`. Filename and path are navigation only.
- Claims, relations, evidence, decisions, transformations and provenance events use
  separate UUIDv4 namespaces. A claim endpoint projects to its owning note only for
  navigation; the two identities never merge.
- Four independent axes are never collapsed:
  - `kind` — what the record or relation is.
  - `status` — how a relation was established: `explicit|inferred|verified|rejected`.
  - `epistemic_status` — `asserted|uncertain|disputed|withdrawn`.
  - `publication` — `unreviewed|accepted|rejected` plus a decision reference.
- `verified`, `accepted` or `disputed` is descriptive data. It is not an approval token
  and never authorizes a write.

## Note frontmatter

```yaml
---
id: 20000000-0000-4000-8000-000000000001
kb_schema: 2
type: overview            # overview|concept|method|reference|trail|source
title: Measurement overview
aliases:
  - Measurement atlas
---
```

Absent `kb_schema` is a legacy note: an existing recognised `type` is kept, otherwise the
note is treated as `reference`, and the filename stem supplies the title. Duplicate UUIDs
quarantine every note sharing the id and any record that cannot bind its endpoint.

## Portable records

Schema v2 stores one JSON envelope per record:

```json
{
  "schema_version": 2,
  "record_type": "relation",
  "record": {
    "id": "40000000-0000-4000-8000-000000000001",
    "source": {"kind": "note", "id": "20000000-0000-4000-8000-000000000001"},
    "target": {"kind": "note", "id": "20000000-0000-4000-8000-000000000002"},
    "kind": "references",
    "status": "verified",
    "epistemic_status": "asserted",
    "evidence_ids": ["30000000-0000-4000-8000-000000000001"],
    "temporal": {
      "observed_at": "2026-12-07T00:00:00Z",
      "valid_from": null,
      "valid_until": null,
      "software": null,
      "version": null
    },
    "publication": {
      "state": "accepted",
      "decision_id": "50000000-0000-4000-8000-000000000001"
    }
  }
}
```

Directories:

```text
.knowledge/policy.json
.knowledge/sources/<source-id>.json
.knowledge/evidence/<uuid>.json
.knowledge/claims/<uuid>.json
.knowledge/relations/<uuid>.json
.knowledge/decisions/<uuid>.json
.knowledge/transformations/<uuid>.json
.knowledge/events/<uuid>.json
.knowledge/originals/sha256/<digest>
```

Encoding is UTF-8, sorted keys, two-space indent, LF and no `NaN`. Every nullable field is
an explicit `null`; unknown fields, duplicate keys, duplicate ids, wrong scalar types,
invalid timestamps and unknown versions are refused rather than repaired.

`Note`, aliases and `KnowledgeTrail` are Markdown projections. They have no separate JSON
file. A trail is an ordinary ordered list:

```markdown
1. [[Concept]] — Read the measurement principle [evidence:30000000-0000-4000-8000-000000000001]
2. [[Reference]] — Inspect the reference table [evidence:30000000-0000-4000-8000-000000000002]
```

## Evidence and source chain

`Source` → `Evidence` → `Claim`/`Relation` → note UUID.

An evidence record binds one anchor to an exact snapshot and excerpt digest:

- **Source anchor**: source id, content hash, half-open byte span and optional section
  label. Source bytes are read from the retained original or a guarded vault path. HTTP
  origins are recorded but never fetched.
- **Note anchor**: note UUID, derived structural node id, document hash, exact source
  span, tree schema version and parser version, with binding `current|archive`. Structural
  node ids are derived coordinates, not note identities.

Validation compares the snapshot digest before offsets, requires the byte range to be
contained by the cited node, and recomputes the excerpt digest. A matching note UUID and
unchanged bytes survive a rename. Changed bytes or a changed heading invalidate a current
anchor as `stale`; an exact archived copy can still be inspected and is labelled
`historical`. No best-effort re-anchoring or filename fallback exists.

Excerpts are produced only on explicit request, are limited to 8 KiB, are rendered as
inert text and never appear in logs or default listings. Binary evidence can be verified
by bytes but cannot be displayed as text. Provenance inspection also re-hashes each cited
attachment on the pinned read session and reports `attachments_missing` explicitly; it
never treats an unreadable companion as an intact citation.

## Review decisions

A `Decision` records what a human reported: subject kind/id, subject digest, evidence
digests, endpoint claim digests for relations, outcome, time, actor label and rationale.
The digests bind the exact approved content:

- Changing a claim statement, evidence anchor or evidence asset under the same UUID no
  longer matches the old decision.
- An `accepted` claim requires a matching accepted decision and exact evidence. An
  accepted relation additionally requires each claim endpoint's claim-binding digest.
- `agent_suggestion` may be stored, but it stays a candidate until re-authored or
  attributed; it cannot become accepted merely by saying so.
- Decisions are descriptive provenance. They do not authenticate the actor, mint a
  permit or authorize a write.

## Typed graph

Confirmed adjacency contains only relations with:
- a valid evidence citation,
- a matching accepted decision and endpoint bindings,
- endpoints that resolve in the snapshot,
- no rejected/inferred promotion, and no supersession cycle.

Kinds: `references`, `supports`, `contradicts`, `depends_on`, `part_of`, `similar_to`,
`derived_from`, `supersedes`. `supports`, `contradicts` and `supersedes` require claim
endpoints. `contradicts` and `similar_to` are symmetric for traversal but stored once.
Ordinary cycles are allowed; supersession cycles are invalid.

Temporal fields are optional and independent: `observed_at`, half-open
`valid_from`/`valid_until`, and an exact `software`/`version` condition. A non-rejected
`supersedes` edge requires `observed_at` and must point from a claim observed later to one
observed earlier. Supersession keeps the earlier assertion and its provenance; the explicit
`supersedes` edge is the trace. There is no winner selection or silent replacement.

## Read-only graph primitives

`kb knowledge path`, `neighbors`, `resolve`, `candidates`, `provenance`, `lint`, `export`
and `check-import` rebuild from the vault on every invocation.

- `GraphQuery` bounds depth, nodes and edges and filters kinds, direction (out/in/both),
  validity time, observation time and exact software version. Command results label the
  selector state as `temporal_filter: unfiltered|filtered`.
- Paths are shortest BFS paths with one deterministic predecessor per endpoint. Results
  are `found|no_path|budget_exhausted|incomplete_snapshot`; unsupported results are never
  invented.
- A target found on the exact last permitted node or edge wins. Exhausting a cap without
  remaining work is not a cutoff.
- `candidates` accepts up to 50 opt-in stdin relation envelopes, only `inferred` and
  `unreviewed`, with exact evidence. Refused proposals are reported per item; accepted
  proposals remain candidate-only and never enter confirmed adjacency.
- `provenance --excerpt` is the only command that displays raw evidence text.
- `export` is a portable envelope, not a vault backup. It re-verifies every record hash,
  rejects an oversized envelope before writing, and performs a final pinned-session
  validation. `check-import` validates the envelope and exact companion bytes without
  writing or trusting destination metadata. Its `graph_digest` includes UUIDs, typed
  edges, evidence anchors, temporal/status fields, decisions, trails and classifications,
  so a changed date or provenance binding changes the digest.

## Entity resolution

Resolution order is deterministic: exact canonical UUID, exact wikilink (with origin note
UUID), normalized title, normalized alias, then low-confidence prefix candidates of at
least three characters. Normalization is Unicode NFC plus casefold and trimmed outer
whitespace. Ties return sorted candidates and never select a winner. Filenames are
navigation hints only.

## Legacy records and migration

Schema-version-1 records are decoded by directory and known shape into read-only views.
They retain the complete original text and unknown extension fields, report
`legacy_record_needs_review`, and list proposed mappings, missing identities/evidence and
retained fields. A preview never rewrites files; migration application belongs to the
production writer.

## Storage-neutral derived rows

Future qualified SQL storage can use:

```text
node(kind, id, note_id)                         key (kind, id)
edge(id, src_kind, src_id, dst_kind, dst_id,
     kind, status, epistemic_status,
     observed_at, valid_from, valid_until,
     software, version)                         key id
edge_evidence(edge_id, evidence_id, ordinal)    key (edge_id, evidence_id)
```

This plan does not ship a SQL schema, import or connection. SQLite/FTS5 remains
`NOT_ADOPTED` under the current dependency policy. v1-06 owns durable index lifecycle if
that policy is resolved.

## Non-goals

No automated semantic extraction from every file, no GraphRAG community clustering, no
mandatory graph database, no semantic merge or auto-verification, no custom viewer, and no
network/model dependency in this milestone.

## See Also

- [Vault format](vault-format.md) — canonical vs local data and `.knowledge/` layout
- [Architecture](architecture.md) — layers, ownership and capability boundaries
- [ADR 0008](adr/0008-portable-knowledge-graph.md) — rationale and trade-offs
