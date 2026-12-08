# Ultra Plan Discovery Marker Repair — 2026-12-08

## Authorization

The project owner explicitly authorized a one-time compatibility repair for the existing
Knot Base v1 Ultra bundles. This includes the following exception:

> A duplicate raw Ultra discovery marker inside `## Original Request` may be replaced
> with equivalent HTML-entity escaping even though `## Original Request` is otherwise
> preserved byte-for-byte.

The same authorization applies to any other affected v1 bundle without requiring the
request to be repeated. The authorization does not permit replacing plans, replanning
completed work, changing task progress, or altering phase files.

## Scope and result

All eight v1 Ultra bundles were inspected. Only `v1-03-knowledge-model-provenance`
contained a second raw `<!-- aif:plan-mode:ultra -->` occurrence inside
`## Original Request`.

| Bundle | Raw markers before | Raw markers after | Original Request marker form | Action |
|---|---:|---:|---|---|
| `v1-01-project-foundation-architecture` | 1 | 1 | `<code>&lt;!-- aif:plan-mode:ultra --&gt;</code>` | Already compliant; no byte change |
| `v1-02-vault-source-ingestion` | 1 | 1 | `&lt;!-- aif:plan-mode:ultra --&gt;` | Already compliant; no byte change |
| `v1-03-knowledge-model-provenance` | 2 | 1 | escaped to `<code>&lt;!-- aif:plan-mode:ultra --&gt;</code>` | Repaired |
| `v1-04-hybrid-knowledge-retrieval` | 1 | 1 | `<code>&lt;!-- aif:plan-mode:ultra --&gt;</code>` | Already compliant; no byte change |
| `v1-05-knowledge-compilation-refactoring` | 1 | 1 | `<code>&lt;!-- aif:plan-mode:ultra --&gt;</code>` | Already compliant; no byte change |
| `v1-06-changeset-approval-safety` | 1 | 1 | `<code>&lt;!-- aif:plan-mode:ultra --&gt;</code>` | Already compliant; no byte change |
| `v1-07-evaluation-quality-benchmarks` | 1 | 1 | descriptive reference only | Already compliant; no byte change |
| `v1-08-cli-sync-release-readiness` | 1 | 1 | `<code>&lt;!-- aif:plan-mode:ultra --&gt;</code>` | Already compliant; no byte change |

The `v1-08` bundle attached to the repair request already contained exactly one raw
marker. It therefore needed no compatibility repair.

## Repaired bundle

- **Plan:** `.ai-factory/plans/v1-03-knowledge-model-provenance/index.md`
- **Plan ID:** `v1-03-knowledge-model-provenance`
- **Top-level marker:** unchanged on line 1.
- **Duplicate occurrence:** the inline-code span in the planning instructions inside
  `## Original Request` was replaced with `<code>&lt;!-- aif:plan-mode:ultra --&gt;</code>`.
- **Rendered result:** unchanged; both forms display the marker text as inline code.
- **Original request snapshot:** `.ai-factory/audit/original-requests/v1-03-knowledge-model-provenance.md`
- **Original request SHA-256:** `5ac4ed8a0b422f51959025412d3b8dd52b35f7e59e19626fb56b4d89ebbb42c4`
- **Byte-level verification:** apart from the authorized span, the entire `index.md` is
  byte-identical to the pre-repair file.

## Preservation evidence

- No phase file was added, removed, renamed, or edited.
- All task checkboxes, including completed `- [x]` entries, are unchanged.
- Plan IDs, requirements, dependencies, phase links, and commit plans are unchanged.
- No replacement plan was created and no completed work was replanned.
- `git status` shows only the one-line `index.md` repair plus the new audit files.

## Bundle integrity checks

The following checks passed for all eight bundles:

- Exactly one raw `<!-- aif:plan-mode:ultra -->` marker in each `index.md`.
- The discovery marker remains the top-level line.
- Every `## Phase Index` link resolves to an existing direct-child phase file.
- No orphan or unlinked phase markdown files exist.
- Every index task maps to exactly one matching `## Task N:` phase section, and vice versa.
- Task anchors match their phase headings.
- Task dependencies reference existing prior tasks.
- Phase Index task ranges match the tasks actually present in each phase file.
- Task checkboxes exist only in `index.md`.
- `## Original Request` contains no raw discovery marker after the repair.

## Future planning rule

For all future `/aif-plan ultra` requests, the user-supplied planning request must never
contain the literal Ultra discovery marker. Refer to it descriptively and let AI Factory
generate the single top-level marker. This rule is recorded in `.ai-factory/RULES.md`.
