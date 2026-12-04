# ADR 0001 — CLI-first edge and inward dependency direction

- Status: Accepted
- Date: 2026-12-04

## Context

Knot Base needs a functional v1 CLI and a future Obsidian/plugin control surface. If
business logic lives in argparse handlers or adapters, later clients either duplicate
it or import unstable internals. The repository starts with no product code.

## Decision

Use a layered, dependency-inward architecture:

```text
cli -> application -> ports -> domain
                 \-> runtime (edge utilities)
bootstrap is the only composition root
```

- `domain` is pure, frozen values and stdlib only.
- `ports` declares `typing.Protocol` providers returning `Result[...]`.
- `application` implements use cases against ports.
- `runtime` holds Linux/XDG, safe-read and diagnostics concerns.
- `cli` is a thin argparse/output projection; exit codes are a CLI projection of
  application error codes.
- No import-time filesystem, network or provider discovery.

## Rejected alternatives

- **Monolithic CLI module.** Fast to start, but couples policy to argparse and blocks
  v2/Obsidian reuse.
- **Plugin auto-discovery/global registry.** Hidden authority and import-time side
  effects; violates fail-closed composition.
- **Framework-heavy dependency injection container.** Adds a third-party dependency for
  little benefit at this scale.

## Consequences

- Later plans implement adapters against stable Protocols.
- A typed error/result vocabulary is shared by CLI and future ACP/MCP/plugin edges.
- Architecture tests can enforce import direction and the writer boundary.

## Evidence

`tests/architecture/test_write_boundary.py`, `tests/architecture/test_port_typing.py`,
and the package/CLI tests.
