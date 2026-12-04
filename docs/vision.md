# Knot Base — Vision

Knot Base (`knot-base`, executable `kb`) is a local-first, human-guided **knowledge
compiler**. It is not a chatbot and not a retrieval demo. It turns heterogeneous
sources and existing rich Obsidian articles into a coherent, readable, interconnected
personal encyclopedia while preserving evidence and original material.

## Principles

- **Local-first and Linux-first.** Python 3.12+ on current Linux distributions,
  XDG base directories, `pathlib`, UTF-8. No platform-specific GUI requirement.
- **Open source only.** Every runtime, build and development component must have a
  reviewed OSI-approved license, including transitive dependencies. No proprietary
  SDK, hosted database, mandatory SaaS or closed binary.
- **Git-first, main-only.** The canonical vault is a Git repository. Knot Base never
  creates branches, worktrees, pull requests or pushes on its own. Implementation
  and vault history stay on `main`; synchronization remains user-controlled.
- **Obsidian-native.** Human-readable Markdown with YAML properties, `[[wikilinks]]`,
  embeds, tables, diagrams, code, formulas, callouts, attachments and citations.
  Uninstalling Knot Base must leave a useful vault.
- **Stable identity.** Every canonical note carries a UUIDv4 in its `id` property,
  independent of filename and path. Source and chunk identifiers are separate
  namespaces.
- **Evidence over summary.** Original bytes, attachments, hashes, locators and
  source-to-output mappings are retained. Refactoring must not silently drop tables,
  figures, code, formulas or citation context.
- **Approval before persistence.** Analysis and indexing may be automatic. Every
  durable knowledge write is staged as a typed, reviewable ChangeSet and applied only
  after explicit human approval bound to exact bytes and revision.
- **One canonical vault, disposable runtime.** Markdown, attachments and approved
  portable metadata live in Git. SQLite/graph/vector indices, caches, queues, logs and
  models live under XDG paths and are rebuildable.
- **Incremental growth.** The first vault may be small. Design for incremental
  operation rather than premature distributed infrastructure.
- **User sovereignty.** Network access is opt-in. Secrets and source content are
  redacted from logs. Imported documents are never executed. Path traversal and
  symlink escape are rejected. Model output never grants permissions.

## v1 and v2 boundaries

**v1 — functional, safe CLI.** The foundation release provides `kb --help`,
`kb version` and `kb doctor`, typed provider contracts, an approval boundary, offline
tests and a portable fixture vault. Later v1 plans add source staging, parsing,
compilation proposals, review/apply, a rebuildable lexical and graph index, optional
providers and local Git convergence.

Planned later v1 command surfaces (not implemented by the foundation):

```text
kb vault inspect
kb source stage <path>
kb analyze <source>
kb proposals list|show|review
kb apply <proposal>
kb recover
kb index rebuild
kb search <query>
kb sync status
```

**v2 — controls inside Obsidian/plugins.** End-user interaction moves into an
Obsidian plugin built on the same application services. No separate visual editor or
web application is planned; the v1 API boundaries (and future ACP/MCP adapters) remain.

## End-to-end flow

```text
selected source bytes
  -> bounded inert parser
  -> analyzers and evidence locators
  -> draft ChangeSet + evidence coverage
  -> human review of preview, operations and omissions
  -> digest/revision-bound approval permit
  -> sole ChangeApplier
  -> canonical Markdown, attachments, originals and portable .knowledge/ metadata
  -> disposable lexical + graph index rebuilt from the vault
```

A durable write is allowed only through the final three steps. At any earlier point
the result is a proposal, an index update or a refusal — never a canonical mutation.
