"""Rebuildable SQLite FTS5 lexical/structural index.

This adapter owns only derived local state under a caller-supplied XDG directory. It has
no vault path, no canonical writer, no approval capability and never touches a note's
bytes. Readers open the database ``mode=ro`` under a shared ``flock``; builds take the
exclusive lock. A generation is published in one transaction, and a schema mismatch or
corruption triggers an atomic sibling rebuild rather than serving partial postings.

SQLite/FTS5 admission is an owner decision recorded in ADR 0009 (public-domain
software). Only Python's standard-library ``sqlite3`` is used; no extension is loaded.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    Revision,
    StructuralNodeId,
    VaultFingerprint,
    VaultRelativePath,
)
from knot_base.domain.results import Err, Ok, Result, err, ok
from knot_base.domain.retrieval_index import (
    BM25_WEIGHTS,
    INDEX_FORMAT_VERSION,
    MAX_INDEX_BYTES,
    MAX_INDEX_UNITS,
    RETRIEVAL_INDEX_SCHEMA_VERSION,
    IndexBuildSummary,
    IndexCoverage,
    IndexRow,
    IndexRowHit,
    SearchFeed,
    SearchOptions,
    SearchUnit,
    SourceLocator,
)
from knot_base.domain.search_tokens import (
    match_expression,
    query_terms,
    ru_stems,
    surface_symbols,
    surface_token,
    tokenize,
)
from knot_base.domain.structure import SourceSpan

BACKEND = "sqlite-fts5"
LOCK_WAIT_SECONDS = 0.25
LOCK_RETRIES = 2
SEARCH_DEADLINE_SECONDS = 1.0
FEED_LIMIT = 100
_LOGICAL_ORDER = "u.note_id, u.start_byte, u.end_byte, u.node_id, u.result_type"
_HEADING_SEPARATOR = "\x1f"
_TAG_SEPARATOR = "\x1f"

_SCHEMA = (
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE note_fingerprints ("
    "note_id TEXT PRIMARY KEY, note_hash TEXT NOT NULL, units_digest TEXT NOT NULL, units INTEGER NOT NULL)",
    "CREATE TABLE units ("
    "rowid INTEGER PRIMARY KEY, note_id TEXT NOT NULL, node_id TEXT NOT NULL, note_hash TEXT NOT NULL,"
    "start_byte INTEGER NOT NULL, end_byte INTEGER NOT NULL, start_line INTEGER NOT NULL, end_line INTEGER NOT NULL,"
    "start_column INTEGER NOT NULL, end_column INTEGER NOT NULL, heading_path TEXT NOT NULL, block_kind TEXT NOT NULL,"
    "path TEXT NOT NULL, result_type TEXT NOT NULL, title TEXT NOT NULL, aliases TEXT NOT NULL,"
    " metadata TEXT NOT NULL, heading TEXT NOT NULL,"
    "body TEXT NOT NULL, caption TEXT NOT NULL, tags TEXT NOT NULL, origin TEXT NOT NULL, evidence_id TEXT,"
    "source_id TEXT, source_hash TEXT, source_start INTEGER, source_end INTEGER)",
    "CREATE INDEX units_note_idx ON units(note_id)",
    "CREATE INDEX units_path_idx ON units(path)",
    "CREATE VIRTUAL TABLE units_fts USING fts5("
    "title, aliases, path, metadata, heading, body, caption, tokenize='unicode61 remove_diacritics 0')",
    "CREATE VIRTUAL TABLE units_surface USING fts5(surface, ru_stem, tokenize='unicode61 remove_diacritics 0')",
)
_SCHEMA_VERSION = RETRIEVAL_INDEX_SCHEMA_VERSION


@dataclass(frozen=True, slots=True)
class _Candidate:
    row_id: int
    feed: SearchFeed
    rank: int


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _units_digest(units: tuple[SearchUnit, ...]) -> str:
    payload = [
        (
            unit.note_id.value,
            unit.node_id if isinstance(unit.node_id, str) else str(unit.node_id),
            unit.span.start_byte,
            unit.span.end_byte,
            unit.heading_path,
            unit.block_kind,
            unit.fields,
            unit.result_type,
            unit.origin,
            unit.evidence_id.value if unit.evidence_id is not None else None,
            None
            if unit.source_locator is None
            else (
                unit.source_locator.source_id,
                unit.source_locator.snapshot_hash.value,
                unit.source_locator.start_byte,
                unit.source_locator.end_byte,
            ),
        )
        for unit in units
    ]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256(encoded)


def _field(unit: SearchUnit, name: str) -> str:
    return unit.field(name)


def _bind_unit(
    cursor: sqlite3.Cursor,
    unit: SearchUnit,
    tags: str,
) -> int:
    locator = unit.source_locator
    cursor.execute(
        "INSERT INTO units (note_id, node_id, note_hash, start_byte, end_byte, start_line, end_line,"
        " start_column, end_column, heading_path, block_kind, path, result_type, title, aliases,"
        " metadata, heading, body,"
        " caption, tags, origin, evidence_id, source_id, source_hash, source_start, source_end)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            unit.note_id.value,
            str(unit.node_id),
            unit.note_hash.value,
            unit.span.start_byte,
            unit.span.end_byte,
            unit.span.start_line,
            unit.span.end_line,
            unit.span.start_column,
            unit.span.end_column,
            _HEADING_SEPARATOR.join(unit.heading_path),
            unit.block_kind,
            unit.field("path"),
            unit.result_type,
            _field(unit, "title"),
            _field(unit, "aliases"),
            _field(unit, "metadata"),
            _field(unit, "heading"),
            _field(unit, "body"),
            _field(unit, "caption"),
            tags,
            unit.origin,
            unit.evidence_id.value if unit.evidence_id is not None else None,
            locator.source_id if locator is not None else None,
            locator.snapshot_hash.value if locator is not None else None,
            locator.start_byte if locator is not None else None,
            locator.end_byte if locator is not None else None,
        ),
    )
    row_id = int(getattr(cursor, "lastrowid", 0) or 0)
    cursor.execute(
        "INSERT INTO units_fts (rowid, title, aliases, path, metadata, heading, body, caption)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            row_id,
            _field(unit, "title"),
            _field(unit, "aliases"),
            unit.field("path"),
            _field(unit, "metadata"),
            _field(unit, "heading"),
            _field(unit, "body"),
            _field(unit, "caption"),
        ),
    )
    surface: list[str] = []
    stems: list[str] = []
    for _name, text in unit.fields:
        for symbol in surface_symbols(text):
            token = surface_token(symbol)
            if token not in surface:
                surface.append(token)
        for term in tokenize(text):
            for stem in ru_stems(term):
                if stem not in stems:
                    stems.append(stem)
    cursor.execute(
        "INSERT INTO units_surface (rowid, surface, ru_stem) VALUES (?, ?, ?)",
        (row_id, " ".join(surface), " ".join(stems)),
    )
    return row_id


def _filters(options: SearchOptions, *, with_source: bool = True) -> tuple[str, list[object]]:
    clauses: list[str] = []
    params: list[object] = []
    if options.note is not None:
        clauses.append("u.note_id = ?")
        params.append(options.note.value)
    if options.path is not None:
        clauses.append("u.path = ?")
        params.append(options.path.value)
    if options.tag is not None:
        clauses.append("instr(u.tags, ?) > 0")
        params.append(_TAG_SEPARATOR + options.tag + _TAG_SEPARATOR)
    if options.heading is not None:
        clauses.append("instr(u.heading_path, ?) > 0")
        params.append(options.heading)
    if with_source and options.source_id is not None:
        clauses.append("u.source_id = ?")
        params.append(options.source_id)
    return (" AND " + " AND ".join(clauses)) if clauses else "", params


class FtsRetrievalIndex:
    """One derived index per checkout identity, rooted outside the vault."""

    def __init__(self, root: Path, vault: VaultFingerprint) -> None:
        if not isinstance(root, Path):
            raise ValueError("retrieval index root must be a path")
        self._root = root / "retrieval" / vault.value
        self._index_path = self._root / "index.sqlite3"
        self._lock_path = self._root / "index.lock"

    @property
    def index_path(self) -> Path:
        return self._index_path

    @property
    def lock_path(self) -> Path:
        return self._lock_path

    def exists(self) -> bool:
        try:
            metadata = os.lstat(self._index_path)
        except FileNotFoundError:
            return False
        except OSError:
            return False
        return stat.S_ISREG(metadata.st_mode)

    def _ensure_root(self) -> None:
        try:
            metadata = os.lstat(self._root)
        except FileNotFoundError:
            self._root.mkdir(parents=True, mode=0o700)
            metadata = os.lstat(self._root)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("retrieval index root must be a real directory")
        if metadata.st_uid != os.getuid():
            raise ValueError("retrieval index root must be owned by the current user")
        if metadata.st_mode & 0o077:
            self._root.chmod(0o700)

    @contextlib.contextmanager
    def _lock(self, *, exclusive: bool, create: bool) -> Iterator[None]:
        flags = os.O_CLOEXEC | os.O_NOFOLLOW
        flags |= os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
        try:
            descriptor = os.open(self._lock_path, flags, 0o600)
        except FileNotFoundError:
            raise _LockMissing from None
        except OSError:
            raise _LockBusy from None
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            deadline = time.monotonic() + LOCK_WAIT_SECONDS
            attempts = 0
            while True:
                try:
                    fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    attempts += 1
                    if attempts > LOCK_RETRIES or time.monotonic() >= deadline:
                        raise _LockBusy from None
                    time.sleep(0.01)
            yield
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _connect_write(self, path: Path) -> sqlite3.Connection:
        connection = sqlite3.connect(str(path), isolation_level=None)
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = DELETE")
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    def _connect_read(self) -> sqlite3.Connection:
        connection = sqlite3.connect(f"file:{quote(str(self._index_path))}?mode=ro", uri=True, isolation_level=None)
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        return connection

    @staticmethod
    def _quick_check(connection: sqlite3.Connection) -> bool:
        row = connection.execute("PRAGMA quick_check").fetchone()
        return bool(row) and row[0] == "ok"

    def _create_schema(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA:
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")

    def _write_meta(self, connection: sqlite3.Connection, generation: str, revision: Revision) -> None:
        connection.execute("DELETE FROM meta")
        for key, value in (
            ("generation", generation),
            ("revision", revision),
            ("backend", BACKEND),
            ("format", INDEX_FORMAT_VERSION),
            ("schema", str(_SCHEMA_VERSION)),
        ):
            connection.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (key, value))

    def generation(self) -> Result[str]:
        try:
            with self._lock(exclusive=False, create=False):
                if not self.exists():
                    return err("NOT_FOUND")
                if self._journal_present():
                    return err("RECOVERY_REQUIRED")
                connection = self._connect_read()
                try:
                    row = connection.execute("SELECT value FROM meta WHERE key = 'generation'").fetchone()
                finally:
                    connection.close()
        except _LockMissing:
            return err("NOT_FOUND")
        except _LockBusy:
            return err("BUSY")
        except sqlite3.Error:
            return err("RECOVERY_REQUIRED")
        return ok(str(row[0])) if row else err("NOT_FOUND")

    def _journal_present(self) -> bool:
        for suffix in ("-journal", "-wal"):
            candidate = self._index_path.with_name(self._index_path.name + suffix)
            try:
                metadata = os.lstat(candidate)
            except FileNotFoundError:
                continue
            except OSError:
                return True
            if metadata.st_size > 0:
                return True
        return False

    def build(
        self,
        *,
        revision: Revision,
        generation: str,
        units: tuple[SearchUnit, ...],
        coverage: IndexCoverage,
        tags_by_note: Mapping[NoteId, tuple[str, ...]],
        rebuild: bool = False,
        revalidate: Callable[[], Result[None]] | None = None,
    ) -> Result[IndexBuildSummary]:
        """Publish a complete generation. Incremental unless ``rebuild`` is requested."""

        started = time.monotonic()
        if len(units) > MAX_INDEX_UNITS:
            return err("INVALID_ARGUMENT")
        try:
            self._ensure_root()
        except (OSError, ValueError):
            return err("UNSAFE_PATH")
        grouped_lists: dict[str, list[SearchUnit]] = {}
        for unit in units:
            grouped_lists.setdefault(unit.note_id.value, []).append(unit)
        grouped = {note_id: tuple(items) for note_id, items in grouped_lists.items()}
        if len(grouped) > MAX_INDEX_UNITS:
            return err("INVALID_ARGUMENT")
        try:
            with self._lock(exclusive=True, create=True):
                reason: str | None = "rebuild_requested" if rebuild else None
                if not self.exists():
                    reason = "missing"
                elif not self._schema_current():
                    reason = "schema_mismatch"
                needs_rebuild = reason is not None
                if not needs_rebuild:
                    try:
                        connection = self._connect_write(self._index_path)
                        if not self._quick_check(connection):
                            connection.close()
                            needs_rebuild = True
                            reason = "corrupt"
                    except sqlite3.Error:
                        needs_rebuild = True
                        reason = "corrupt"
                if needs_rebuild:
                    return self._rebuild(
                        revision=revision,
                        generation=generation,
                        grouped=grouped,
                        coverage=coverage,
                        tags_by_note=tags_by_note,
                        revalidate=revalidate,
                        started=started,
                        reason=reason,
                    )
                return self._incremental(
                    revision=revision,
                    generation=generation,
                    grouped=grouped,
                    coverage=coverage,
                    tags_by_note=tags_by_note,
                    revalidate=revalidate,
                    started=started,
                    reason=reason,
                )
        except _LockBusy:
            return err("BUSY")
        except _LockMissing:
            return err("IO_FAILURE")
        except sqlite3.Error:
            return err("RECOVERY_REQUIRED")
        except OSError:
            return err("IO_FAILURE")

    def _schema_current(self) -> bool:
        try:
            connection = sqlite3.connect(f"file:{quote(str(self._index_path))}?mode=ro", uri=True)
        except sqlite3.Error:
            return False
        try:
            row = connection.execute("PRAGMA user_version").fetchone()
            return bool(row) and int(row[0]) == _SCHEMA_VERSION
        except sqlite3.Error:
            return False
        finally:
            connection.close()

    def _copy_database(self, source: Path, target: Path) -> Result[None]:
        try:
            source_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            return err("IO_FAILURE")
        descriptor: int | None = None
        try:
            descriptor = os.open(
                target,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
            )
            while True:
                chunk = os.read(source_fd, 256 * 1024)
                if not chunk:
                    break
                written = 0
                while written < len(chunk):
                    written += os.write(descriptor, chunk[written:])
            os.fsync(descriptor)
        except OSError:
            return err("IO_FAILURE")
        finally:
            os.close(source_fd)
            if descriptor is not None:
                os.close(descriptor)
        return ok(None)

    @staticmethod
    def _remove_scratch(path: Path) -> None:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        for suffix in ("-journal", "-wal", "-shm"):
            with contextlib.suppress(OSError):
                path.with_name(path.name + suffix).unlink(missing_ok=True)

    def _sidecar_is_safe(self, path: Path) -> bool:
        for suffix in ("-journal", "-wal", "-shm"):
            candidate = path.with_name(path.name + suffix)
            try:
                metadata = os.lstat(candidate)
            except FileNotFoundError:
                continue
            except OSError:
                return False
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                return False
            if metadata.st_size > 0:
                return False
        return True

    def _incremental(
        self,
        *,
        revision: Revision,
        generation: str,
        grouped: dict[str, tuple[SearchUnit, ...]],
        coverage: IndexCoverage,
        tags_by_note: Mapping[NoteId, tuple[str, ...]],
        revalidate: Callable[[], Result[None]] | None,
        started: float,
        reason: str | None = None,
    ) -> Result[IndexBuildSummary]:
        if self._journal_present():
            return err("RECOVERY_REQUIRED")
        try:
            reader = self._connect_read()
            try:
                existing = {
                    row[0]: (row[1], row[2], int(row[3]))
                    for row in reader.execute("SELECT note_id, note_hash, units_digest, units FROM note_fingerprints")
                }
                meta = reader.execute("SELECT value FROM meta WHERE key = 'generation'").fetchone()
                current_generation = str(meta[0]) if meta else None
                current_units = int(reader.execute("SELECT COUNT(*) FROM units").fetchone()[0])
            finally:
                reader.close()
        except sqlite3.Error:
            return err("RECOVERY_REQUIRED")
        removed_ids = sorted(set(existing) - set(grouped))
        changed_ids: list[str] = []
        unchanged = 0
        for note_id in sorted(grouped):
            note_units = grouped[note_id]
            digest = _units_digest(note_units)
            note_hash = note_units[0].note_hash.value if note_units else ""
            current = existing.get(note_id)
            if current == (note_hash, digest, len(note_units)):
                unchanged += 1
            else:
                changed_ids.append(note_id)
        added = sum(1 for note_id in changed_ids if note_id not in existing)
        updated = len(changed_ids) - added

        def make_summary(units: int, *, durability_uncertain: bool = False) -> IndexBuildSummary:
            return IndexBuildSummary(
                generation=generation,
                revision=revision,
                backend=BACKEND,
                added=added,
                updated=updated,
                removed=len(removed_ids),
                unchanged=unchanged,
                units=units,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                rebuilt=False,
                coverage=coverage,
                scanned=len(grouped),
                reason=reason,
                durability_uncertain=durability_uncertain,
            )

        if not changed_ids and not removed_ids:
            if current_generation == generation:
                return ok(make_summary(current_units))
            connection = self._connect_write(self._index_path)
            try:
                connection.execute("BEGIN IMMEDIATE")
                self._write_meta(connection, generation, revision)
                connection.execute("COMMIT")
            except sqlite3.Error:
                with contextlib.suppress(sqlite3.Error):
                    connection.execute("ROLLBACK")
                return err("RECOVERY_REQUIRED")
            finally:
                connection.close()
            return ok(make_summary(current_units))

        scratch = self._index_path.with_name(f".incremental-{os.getpid()}-{int(started * 1000)}.sqlite3")
        if scratch.exists() or scratch.is_symlink():
            return err("UNSAFE_PATH")
        copied = self._copy_database(self._index_path, scratch)
        if isinstance(copied, Err):
            self._remove_scratch(scratch)
            return copied
        connection = self._connect_write(scratch)
        total = current_units
        try:
            connection.execute("BEGIN IMMEDIATE")
            for note_id in removed_ids:
                self._delete_note(connection, note_id)
            for note_id in changed_ids:
                note_units = grouped[note_id]
                self._delete_note(connection, note_id)
                note_tags = tags_by_note.get(note_units[0].note_id, ())
                tags = _TAG_SEPARATOR + _TAG_SEPARATOR.join(note_tags) + _TAG_SEPARATOR
                cursor = connection.cursor()
                for unit in note_units:
                    _bind_unit(cursor, unit, tags)
                connection.execute(
                    "INSERT OR REPLACE INTO note_fingerprints (note_id, note_hash, units_digest, units)"
                    " VALUES (?, ?, ?, ?)",
                    (
                        note_id,
                        note_units[0].note_hash.value,
                        _units_digest(note_units),
                        len(note_units),
                    ),
                )
            self._write_meta(connection, generation, revision)
            total = int(connection.execute("SELECT COUNT(*) FROM units").fetchone()[0])
            if total > MAX_INDEX_UNITS:
                connection.execute("ROLLBACK")
                self._remove_scratch(scratch)
                return err("INVALID_ARGUMENT")
            if revalidate is not None:
                checked = revalidate()
                if not isinstance(checked, Ok):
                    connection.execute("ROLLBACK")
                    self._remove_scratch(scratch)
                    return err(checked.error.code)
            connection.execute("COMMIT")
            integrity = connection.execute("INSERT INTO units_fts (units_fts) VALUES ('integrity-check')")
            integrity.close()
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                connection.execute("ROLLBACK")
            self._remove_scratch(scratch)
            return err("RECOVERY_REQUIRED")
        finally:
            connection.close()
        try:
            if scratch.stat().st_size > MAX_INDEX_BYTES:
                self._remove_scratch(scratch)
                return err("INVALID_ARGUMENT")
            descriptor = os.open(scratch, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except OSError:
            self._remove_scratch(scratch)
            return err("IO_FAILURE")
        if revalidate is not None:
            checked = revalidate()
            if not isinstance(checked, Ok):
                self._remove_scratch(scratch)
                return err(checked.error.code)
        if not self._sidecar_is_safe(self._index_path) or not self._sidecar_is_safe(scratch):
            self._remove_scratch(scratch)
            return err("RECOVERY_REQUIRED")
        try:
            scratch.replace(self._index_path)
        except OSError:
            self._remove_scratch(scratch)
            return err("IO_FAILURE")
        try:
            directory = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            return ok(make_summary(total, durability_uncertain=True))
        return ok(make_summary(total))

    def _rebuild(
        self,
        *,
        revision: Revision,
        generation: str,
        grouped: dict[str, tuple[SearchUnit, ...]],
        coverage: IndexCoverage,
        tags_by_note: Mapping[NoteId, tuple[str, ...]],
        revalidate: Callable[[], Result[None]] | None,
        started: float,
        reason: str | None = None,
    ) -> Result[IndexBuildSummary]:
        temporary = self._index_path.with_name(f".rebuild-{os.getpid()}-{int(started * 1000)}")
        if temporary.exists() or temporary.is_symlink():
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
        connection = self._connect_write(temporary)
        total = 0
        try:
            self._create_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            for note_id in sorted(grouped):
                note_units = grouped[note_id]
                note_tags = tags_by_note.get(note_units[0].note_id, ())
                tags = _TAG_SEPARATOR + _TAG_SEPARATOR.join(note_tags) + _TAG_SEPARATOR
                cursor = connection.cursor()
                for unit in note_units:
                    _bind_unit(cursor, unit, tags)
                connection.execute(
                    "INSERT OR REPLACE INTO note_fingerprints (note_id, note_hash, units_digest, units)"
                    " VALUES (?, ?, ?, ?)",
                    (note_id, note_units[0].note_hash.value, _units_digest(note_units), len(note_units)),
                )
            self._write_meta(connection, generation, revision)
            if revalidate is not None:
                checked = revalidate()
                if not isinstance(checked, Ok):
                    connection.execute("ROLLBACK")
                    return err(checked.error.code)
            connection.execute("COMMIT")
            integrity = connection.execute("INSERT INTO units_fts (units_fts) VALUES ('integrity-check')")
            integrity.close()
            total = int(connection.execute("SELECT COUNT(*) FROM units").fetchone()[0])
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                connection.execute("ROLLBACK")
            return err("RECOVERY_REQUIRED")
        finally:
            connection.close()
        if total > MAX_INDEX_UNITS:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            return err("INVALID_ARGUMENT")
        descriptor = os.open(temporary, os.O_RDONLY | os.O_CLOEXEC)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        temporary.replace(self._index_path)
        for suffix in ("-journal", "-wal"):
            sidecar = self._index_path.with_name(self._index_path.name + suffix)
            try:
                metadata = os.lstat(sidecar)
            except FileNotFoundError:
                continue
            except OSError:
                return err("IO_FAILURE")
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                return err("UNSAFE_PATH")
            with contextlib.suppress(OSError):
                sidecar.unlink()
        directory = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        size = self._index_path.stat().st_size
        if size > MAX_INDEX_BYTES:
            return err("INVALID_ARGUMENT")
        return ok(
            IndexBuildSummary(
                generation=generation,
                revision=revision,
                backend=BACKEND,
                added=len(grouped),
                updated=0,
                removed=0,
                unchanged=0,
                units=total,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                rebuilt=True,
                coverage=coverage,
                scanned=len(grouped),
                reason=reason,
            )
        )

    def _delete_note(self, connection: sqlite3.Connection, note_id: str) -> None:
        rowids = [row[0] for row in connection.execute("SELECT rowid FROM units WHERE note_id = ?", (note_id,))]
        _delete_rowids(connection, rowids)
        connection.execute("DELETE FROM note_fingerprints WHERE note_id = ?", (note_id,))

    def _delete_all(self, connection: sqlite3.Connection) -> None:
        rowids = [row[0] for row in connection.execute("SELECT rowid FROM units")]
        _delete_rowids(connection, rowids)
        connection.execute("DELETE FROM note_fingerprints")

    def search(self, generation: str, options: SearchOptions) -> Result[tuple[IndexRowHit, ...]]:
        """Return ranked per-feed rows; grounding and fusion happen in the application."""

        try:
            with self._lock(exclusive=False, create=False):
                if not self.exists():
                    return err("NOT_FOUND")
                if self._journal_present():
                    return err("RECOVERY_REQUIRED")
                connection = self._connect_read()
                try:
                    if not self._quick_check(connection):
                        return err("RECOVERY_REQUIRED")
                    row = connection.execute("SELECT value FROM meta WHERE key = 'generation'").fetchone()
                    if not row or row[0] != generation:
                        return err("STALE_REVISION")
                    connection.execute("BEGIN")
                    try:
                        return self._feeds(connection, options)
                    finally:
                        connection.execute("COMMIT")
                finally:
                    connection.close()
        except _LockMissing:
            return err("NOT_FOUND")
        except _LockBusy:
            return err("BUSY")
        except sqlite3.Error:
            return err("RECOVERY_REQUIRED")
        except OSError:
            return err("IO_FAILURE")

    def _feeds(self, connection: sqlite3.Connection, options: SearchOptions) -> Result[tuple[IndexRowHit, ...]]:
        default_feeds = {"identity", "lexical", "surface", "structural", "suffix"}
        enabled = set(options.feeds) if options.feeds is not None else default_feeds
        deadline = time.monotonic() + SEARCH_DEADLINE_SECONDS
        candidates: list[_Candidate] = []
        feed_order: tuple[SearchFeed, ...] = ("identity", "lexical", "surface", "structural", "suffix")
        for feed in feed_order:
            if feed not in enabled:
                continue
            rows = self._feed(connection, feed, options)
            if time.monotonic() > deadline:
                return err("UNAVAILABLE")
            for rank, row_id in enumerate(rows, start=1):
                candidates.append(_Candidate(row_id, feed, rank))
        if not candidates:
            return ok(())
        unique = tuple(sorted({item.row_id for item in candidates}))
        placeholders = ",".join("?" for _ in unique)
        hydrated = {
            int(row[0]): self._row(row)
            for row in connection.execute(f"SELECT * FROM units WHERE rowid IN ({placeholders})", unique)
        }
        hits = [
            IndexRowHit(row=hydrated[item.row_id], feed=item.feed, rank=item.rank)
            for item in candidates
            if item.row_id in hydrated
        ]
        return ok(tuple(hits))

    def _feed(self, connection: sqlite3.Connection, feed: SearchFeed, options: SearchOptions) -> list[int]:
        clause, params = _filters(options)
        terms = query_terms(options.query)
        if feed == "identity":
            query = options.query.strip()
            statement = (
                "SELECT u.rowid FROM units u WHERE (u.note_id = ? OR u.path = ? OR u.title = ?)"
                f"{clause} ORDER BY {_LOGICAL_ORDER} LIMIT {FEED_LIMIT}"
            )
            return [int(row[0]) for row in connection.execute(statement, [query, query, query, *params])]
        if feed == "lexical":
            expression = match_expression(terms)
            if not expression:
                return []
            weights = ", ".join(str(weight) for weight in BM25_WEIGHTS)
            statement = (
                "SELECT u.rowid FROM units_fts JOIN units u ON u.rowid = units_fts.rowid"
                f" WHERE units_fts MATCH ?{clause} ORDER BY bm25(units_fts, {weights}), "
                f"{_LOGICAL_ORDER} LIMIT {FEED_LIMIT}"
            )
            return [int(row[0]) for row in connection.execute(statement, [expression, *params])]
        if feed == "structural":
            expression = " OR ".join(f'heading : "{term.replace(chr(34), chr(34) * 2)}"' for term in terms)
            if not expression:
                return []
            weights = ", ".join(str(weight) for weight in BM25_WEIGHTS)
            statement = (
                "SELECT u.rowid FROM units_fts JOIN units u ON u.rowid = units_fts.rowid"
                f" WHERE units_fts MATCH ?{clause} ORDER BY bm25(units_fts, {weights}), "
                f"{_LOGICAL_ORDER} LIMIT {FEED_LIMIT}"
            )
            return [int(row[0]) for row in connection.execute(statement, [expression, *params])]
        if feed == "surface":
            symbols = [surface_token(item) for item in surface_symbols(options.query)]
            expression = " OR ".join(f'surface : "{item}"' for item in symbols)
            if not expression:
                return []
            statement = (
                "SELECT u.rowid FROM units_surface JOIN units u ON u.rowid = units_surface.rowid"
                f" WHERE units_surface MATCH ?{clause} ORDER BY {_LOGICAL_ORDER} LIMIT {FEED_LIMIT}"
            )
            return [int(row[0]) for row in connection.execute(statement, [expression, *params])]
        stems: list[str] = []
        for term in terms:
            for stem in ru_stems(term):
                if stem not in stems:
                    stems.append(stem)
        expression = " OR ".join(f'ru_stem : "{item}"' for item in stems)
        if not expression:
            return []
        statement = (
            "SELECT u.rowid FROM units_surface JOIN units u ON u.rowid = units_surface.rowid"
            f" WHERE units_surface MATCH ?{clause} ORDER BY {_LOGICAL_ORDER} LIMIT {FEED_LIMIT}"
        )
        return [int(row[0]) for row in connection.execute(statement, [expression, *params])]

    @staticmethod
    def _row(row: tuple[object, ...]) -> IndexRow:
        (
            rowid,
            note_id,
            node_id,
            note_hash,
            start_byte,
            end_byte,
            start_line,
            end_line,
            start_column,
            end_column,
            heading_path,
            block_kind,
            path,
            result_type,
            title,
            aliases,
            metadata,
            heading,
            body,
            caption,
            _tags,
            origin,
            evidence_id,
            source_id,
            source_hash,
            source_start,
            source_end,
        ) = row
        locator = None
        if source_id is not None and source_hash is not None and source_start is not None and source_end is not None:
            locator = SourceLocator(
                str(source_id),
                ContentHash(str(source_hash)),
                int(str(source_start)),
                int(str(source_end)),
            )
        from knot_base.domain.knowledge import EvidenceId

        return IndexRow(
            row_id=int(str(rowid)),
            note_id=NoteId(str(note_id)),
            note_hash=ContentHash(str(note_hash)),
            node_id=StructuralNodeId(str(node_id)),
            span=SourceSpan(
                int(str(start_byte)),
                int(str(end_byte)),
                int(str(start_line)),
                int(str(end_line)),
                int(str(start_column)),
                int(str(end_column)),
            ),
            heading_path=tuple(str(heading_path).split(_HEADING_SEPARATOR)) if heading_path else (),
            block_kind=str(block_kind),
            path=VaultRelativePath(str(path)),
            result_type=result_type,  # type: ignore[arg-type]
            title=str(title),
            aliases=str(aliases),
            metadata=str(metadata),
            heading=str(heading),
            body=str(body),
            caption=str(caption),
            origin=origin,  # type: ignore[arg-type]
            evidence_id=EvidenceId.parse(str(evidence_id)) if evidence_id is not None else None,
            source_locator=locator,
        )


def _delete_rowids(connection: sqlite3.Connection, rowids: list[int]) -> None:
    for start in range(0, len(rowids), 500):
        chunk = rowids[start : start + 500]
        placeholders = ",".join("?" for _ in chunk)
        connection.execute(f"DELETE FROM units_fts WHERE rowid IN ({placeholders})", chunk)
        connection.execute(f"DELETE FROM units_surface WHERE rowid IN ({placeholders})", chunk)
        connection.execute(f"DELETE FROM units WHERE rowid IN ({placeholders})", chunk)


class _LockBusy(Exception):
    pass


class _LockMissing(Exception):
    pass


__all__ = ["BACKEND", "FtsRetrievalIndex"]
