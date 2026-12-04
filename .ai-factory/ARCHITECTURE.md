# Knot Base — Architecture Summary

Full rationale lives in `docs/architecture.md`, `docs/adr/` and
`docs/threat-model.md`.

## Layers and dependency direction

```text
cli / bootstrap (edges)
        |
application (use cases)
        |
ports (Protocols)
        |
domain (stdlib-only frozen values)

runtime/* = Linux XDG, safe reads, settings, doctor (edge utilities)
```

- `domain` imports only stdlib and `knot_base.domain`.
- `ports` imports `domain`.
- `application` imports `domain` and `ports`.
- Concrete adapters import inward; they never receive a vault root write handle.
- `bootstrap.py` is the only composition root. It builds separate frozen bundles for
  read/analysis, review and apply. Read/analysis gets neither gateway nor applier;
  review gets only the review gateway; apply gets only verifier + applier.

## Canonical write boundary

Analysis/indexing may run automatically. Durable writes are immutable typed
`ChangeSet`s (`Create`, `Replace`, `Move`, `Archive`, `PublishMetadata`) with evidence
mappings and issues. A human reviews the exact digest, scope and checkout binding; an
in-process single-use `ApplyPermit` is verified against the live root device/inode. The
sole `ChangeApplier` validates preconditions, journals and writes. Plan 05 implements the
production writer/recovery engine; the foundation ships contracts, fakes and an AST
boundary test only.

## Data ownership

Canonical: vault Markdown, attachments, `.knowledge/` approved policy/decisions/
relations/source mappings/originals. Local and rebuildable: XDG indices, caches, staged
input, proposals, queues, logs, locks, models. Canonical vault wins if local state lags.

## Enforced boundaries

- `tests/architecture/test_write_boundary.py` checks import direction, writer
  capability holders, raw filesystem writes, dynamic imports and permit minting.
- `tests/architecture/test_port_typing.py` proves disjoint identity types.
- `tests/unit/test_safe_read.py` covers traversal, symlinks, hard links, special files,
  swaps, size limits and procfs failure.
- `docs/threat-model.md` maps T1–T14 threats to tests/owners.
