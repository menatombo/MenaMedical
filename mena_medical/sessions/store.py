"""Optional local session store (SQLite), separate from the knowledge database.

Guarantees
----------
* Opt-in only: the store is never created unless persistence is enabled in
  config *and* the operator accepts the startup consent prompt for that run;
  ``SessionStore.open`` with ``create=False`` never creates a file.
* Consent decisions that enable or stop saving are kept as lifecycle notes
  (``lifecycle_notes``: kind, mechanism, timestamp, expiry). They contain no
  personal data and follow the same bounded retention as sessions.
* Each session row records the session id, pathway id and version, the stored
  pathway definition hash, content class, state format, lifecycle state,
  escalation flag, timestamps, a bounded expiry, the codec name and a snapshot.
* Events are stored in order, one row per audit event, keyed by
  (session_id, seq) with a UNIQUE event hash. Triggers make events
  append-only and reject out-of-order or duplicate sequence numbers. Each event
  hash chains to the previous one (SHA-256 over the stored bytes), so
  truncation, reordering or accidental corruption is detected. The chain is
  an integrity check, not tamper-proofing against someone who can rewrite the
  whole file.
* Original answers, corrections, acknowledgments and escalation history are
  part of the event log and are never rewritten.
* Every write is one ``BEGIN IMMEDIATE`` transaction with ``synchronous=FULL``;
  an interrupted write rolls back to the previous committed state.
* A saved session is never reinterpreted against different protocol content:
  if the stored definition hash differs from the loaded pathway version, the
  session is returned read-only (events only, no restore); if the pathway
  version is not available, it is blocked.
* A damaged file or a newer storage format is reported and left untouched.
* Retention is bounded (``expires_at``); expired sessions are purged when the
  store opens. Deleting one session or all sessions is logical deletion in
  SQLite (with ``secure_delete`` and a VACUUM); it is not guaranteed physical
  erasure on SSDs (see docs/SESSION_PERSISTENCE.md).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..assessment.engine import STATE_FORMAT, AssessmentEngine, AssessmentState
from ..config import MAX_SESSION_RETENTION_DAYS
from ..errors import (MenaMedicalError, SessionStoreCorruptError, SessionStoreError,
                      SessionStoreIncompatibleError, StateValidationError)
from .codec import NULL_CODEC, SessionCodec, check_codec_for_content

STORE_FORMAT = 2  # 2: lifecycle_notes table (startup consent decisions)
GENESIS_HASH = "0" * 64

LOAD_OK = "ok"
LOAD_PROTOCOL_MISMATCH = "protocol_mismatch"  # read-only: events shown, state not restored
LOAD_BLOCKED = "blocked"                      # cannot be opened by this build/content
LOAD_CORRUPT = "corrupt"                      # failed integrity checks

_SCHEMA = """
CREATE TABLE store_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE sessions (
    session_id        TEXT PRIMARY KEY,
    pathway_id        TEXT NOT NULL,
    pathway_version   TEXT NOT NULL,
    definition_sha256 TEXT NOT NULL,
    content_class     TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    state_format      INTEGER NOT NULL,
    lifecycle         TEXT NOT NULL CHECK (lifecycle IN ('in_progress', 'complete')),
    escalated         INTEGER NOT NULL CHECK (escalated IN (0, 1)),
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    expires_at        TEXT NOT NULL,
    event_count       INTEGER NOT NULL CHECK (event_count >= 1),
    head_hash         TEXT NOT NULL,
    codec             TEXT NOT NULL,
    snapshot          BLOB NOT NULL,
    snapshot_sha256   TEXT NOT NULL
);
CREATE TABLE session_events (
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL CHECK (seq >= 1),
    action     TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    event_hash TEXT NOT NULL UNIQUE,
    payload    BLOB NOT NULL,
    PRIMARY KEY (session_id, seq)
);
CREATE TABLE lifecycle_notes (
    note_id     INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('persistence_consent_accepted', 'persistence_stopped')),
    mechanism   TEXT NOT NULL CHECK (mechanism IN ('startup_prompt', 'operator_stop')),
    recorded_at TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
CREATE TRIGGER trg_session_events_append_only
BEFORE UPDATE ON session_events
BEGIN
    SELECT RAISE(ABORT, 'session events are append-only');
END;
CREATE TRIGGER trg_session_events_in_order
BEFORE INSERT ON session_events
WHEN NEW.seq <> COALESCE((SELECT MAX(seq) FROM session_events WHERE session_id = NEW.session_id), 0) + 1
BEGIN
    SELECT RAISE(ABORT, 'session events must be appended in order without gaps or duplicates');
END;
"""
# Damaged files can surface as SQLite errors or as undecodable text values.
_DB_ERRORS = (sqlite3.Error, UnicodeDecodeError, ValueError)
_TABLES = {"store_meta", "sessions", "session_events", "lifecycle_notes"}
NOTE_KINDS = {"persistence_consent_accepted": "startup_prompt", "persistence_stopped": "operator_stop"}


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def chain_hash(prev_hash: str, session_id: str, seq: int, payload: bytes) -> str:
    h = hashlib.sha256()
    h.update(prev_hash.encode("ascii"))
    h.update(b"\x1f")
    h.update(session_id.encode("utf-8"))
    h.update(b"\x1f")
    h.update(str(seq).encode("ascii"))
    h.update(b"\x1f")
    h.update(payload)
    return h.hexdigest()


def _utc(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class SessionSummary:
    session_id: str
    pathway_id: str
    pathway_version: str
    lifecycle: str
    escalated: bool
    created_at: str
    updated_at: str
    expires_at: str
    event_count: int


@dataclass
class LoadResult:
    status: str
    message: str
    state: Optional[AssessmentState] = None
    events: List[Dict[str, Any]] = field(default_factory=list)
    summary: Optional[SessionSummary] = None

    @property
    def read_only(self) -> bool:
        return self.status != LOAD_OK


class SessionStore:
    """Use ``SessionStore.open``; see the module docstring for guarantees."""

    def __init__(self, conn: sqlite3.Connection, path: Path, engine: AssessmentEngine,
                 definition_hash: Callable[[str, str], Optional[str]], content_class: str,
                 codec: SessionCodec, retention_days: int, now: Callable[[], datetime]):
        self._conn = conn
        self.path = path
        self._engine = engine
        self._definition_hash = definition_hash
        self.content_class = content_class
        self.codec = codec
        self.retention_days = retention_days
        self._now = now

    # -- opening ------------------------------------------------------------------
    @classmethod
    def open(cls, path: Path, engine: AssessmentEngine, definition_hash: Callable[[str, str], Optional[str]],
             content_class: str = "synthetic", codec: SessionCodec = NULL_CODEC, retention_days: int = 7,
             create: bool = False, now: Optional[Callable[[], datetime]] = None,
             busy_timeout: float = 5.0) -> "SessionStore":
        """Open (and, only if ``create``, create) the store. Raises
        SessionStoreError subclasses; never modifies a damaged or newer file."""
        check_codec_for_content(codec, content_class)
        if not isinstance(retention_days, int) or isinstance(retention_days, bool) \
                or not 1 <= retention_days <= MAX_SESSION_RETENTION_DAYS:
            raise SessionStoreError("Session retention must be a bounded number of days.")
        path = Path(path)
        now = now or (lambda: datetime.now(timezone.utc))
        if not path.exists():
            if not create:
                raise SessionStoreError("No session store exists (session persistence was never enabled).")
            cls._create_atomically(path, codec, now)
        cls._inspect_read_only(path, codec)
        try:
            conn = sqlite3.connect(str(path), isolation_level=None, timeout=busy_timeout)
        except (OSError,) + _DB_ERRORS as exc:
            raise SessionStoreError("The session store could not be opened.") from exc
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("PRAGMA temp_store = MEMORY")
            conn.execute("PRAGMA synchronous = FULL")
        except _DB_ERRORS as exc:
            conn.close()
            raise SessionStoreError("The session store could not be prepared.") from exc
        store = cls(conn, path, engine, definition_hash, content_class, codec, retention_days, now)
        try:
            store.purge_expired()
        except SessionStoreError:
            store.close()
            raise
        return store

    @staticmethod
    def _create_atomically(path: Path, codec: SessionCodec, now: Callable[[], datetime]) -> None:
        """Build a complete store in a temporary file beside ``path`` and move
        it into place only if ``path`` still does not exist. Another instance
        therefore never sees a half-created store, and an existing file (ours
        or anyone's) is never overwritten."""
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.creating")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(tmp), isolation_level=None)
            try:
                conn.execute("PRAGMA journal_mode = WAL")  # persistent in the file header
                conn.execute("BEGIN IMMEDIATE")
                for stmt in _split_sql(_SCHEMA):
                    conn.execute(stmt)
                for key, value in (("store_format", str(STORE_FORMAT)), ("codec", codec.name),
                                   ("created_at", _utc(now()))):
                    conn.execute("INSERT INTO store_meta(key, value) VALUES (?, ?)", (key, value))
                conn.execute("COMMIT")
            finally:
                conn.close()
            try:
                if os.name == "nt":
                    os.rename(tmp, path)  # Windows: fails if the target exists (never overwrites)
                else:
                    os.link(tmp, path)    # POSIX: atomic, fails if the target exists
            except FileExistsError:
                pass  # created meanwhile by another instance; it is inspected next
        except (OSError,) + _DB_ERRORS as exc:
            raise SessionStoreError("The session store could not be created.") from exc
        finally:
            for leftover in (tmp, Path(f"{tmp}-wal"), Path(f"{tmp}-shm"), Path(f"{tmp}-journal")):
                try:
                    leftover.unlink()
                except OSError:
                    pass

    @staticmethod
    def _inspect_read_only(path: Path, codec: SessionCodec) -> None:
        try:
            ro = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        except _DB_ERRORS as exc:
            raise SessionStoreCorruptError("The session store file could not be read; it was left untouched.") from exc
        try:
            try:
                if ro.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise SessionStoreCorruptError("The session store failed its integrity check; it was left "
                                                   "untouched.")
                tables = {r[0] for r in ro.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if "store_meta" in tables:
                    # A store from another format version is incompatible, not damaged; check this
                    # before the exact schema comparison so the operator gets the right message.
                    early = dict(ro.execute("SELECT key, value FROM store_meta").fetchall())
                    fmt = early.get("store_format")
                    if isinstance(fmt, str) and fmt.isdigit() and int(fmt) != STORE_FORMAT:
                        raise SessionStoreIncompatibleError(
                            "The session store was written by a different version of the app (storage "
                            f"format {fmt}); it was left untouched and cannot be opened by this build.")
                if not _TABLES <= tables:
                    raise SessionStoreCorruptError("The file is not a Mena Medical session store; it was left "
                                                   "untouched.")
                if _schema_objects(ro) != _expected_schema():
                    raise SessionStoreCorruptError("The session store's schema (tables or safeguards) does not "
                                                   "match this build; it was left untouched.")
                meta = dict(ro.execute("SELECT key, value FROM store_meta").fetchall())
            except _DB_ERRORS as exc:
                raise SessionStoreCorruptError("The session store file is damaged; it was left untouched.") from exc
        finally:
            ro.close()
        fmt = meta.get("store_format")
        if fmt is None or not fmt.isdigit():
            raise SessionStoreCorruptError("The session store has no valid format marker; it was left untouched.")
        if int(fmt) != STORE_FORMAT:
            raise SessionStoreIncompatibleError(
                "The session store was written by a different version of the app (storage format "
                f"{fmt}); it was left untouched and cannot be opened by this build.")
        if meta.get("codec") != codec.name:
            raise SessionStoreIncompatibleError("The session store uses a different storage codec; it was left "
                                                "untouched.")

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # -- writing ----------------------------------------------------------------------
    def save(self, state: AssessmentState) -> None:
        """Persist ``state`` in one transaction. The state must pass full engine
        validation and must extend (never rewrite) the events already stored."""
        if not isinstance(state, AssessmentState):
            raise SessionStoreError("Only assessment states can be saved.")
        data = state.to_dict()
        try:
            self._engine.restore(data)
        except MenaMedicalError as exc:
            raise SessionStoreError("The session failed validation and was not saved.") from exc
        def_hash = self._definition_hash(state.pathway_id, state.version)
        if not def_hash:
            raise SessionStoreError("The session's pathway version is not available; it was not saved.")
        now = _utc(self._now())
        conn = self._require_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (state.session_id,)).fetchone()
            prev_hash, stored = GENESIS_HASH, 0
            if row is not None:
                if (row["pathway_id"], row["pathway_version"], row["definition_sha256"], row["codec"]) != \
                        (state.pathway_id, state.version, def_hash, self.codec.name):
                    raise SessionStoreError("The stored session belongs to different protocol content; not saved.")
                stored_events = self._verified_events(conn, state.session_id, row)
                stored = len(stored_events)
                if stored > len(state.audit) or any(
                        _canonical(a) != _canonical(b) for a, b in zip(stored_events, state.audit)):
                    raise SessionStoreError("The session history does not extend the stored history; not saved.")
                prev_hash = row["head_hash"]
            new_rows = []
            for ev in state.audit[stored:]:
                payload = self.codec.encode(_canonical(ev))
                h = chain_hash(prev_hash, state.session_id, ev["seq"], payload)
                new_rows.append((state.session_id, ev["seq"], ev["action"], prev_hash, h, payload))
                prev_hash = h
            snapshot = self.codec.encode(_canonical(data))
            snap_hash = hashlib.sha256(snapshot).hexdigest()
            if row is None:
                expires = _utc(self._now() + timedelta(days=self.retention_days))
                conn.execute(
                    "INSERT INTO sessions(session_id, pathway_id, pathway_version, definition_sha256, content_class,"
                    " state_format, lifecycle, escalated, created_at, updated_at, expires_at, event_count, head_hash,"
                    " codec, snapshot, snapshot_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (state.session_id, state.pathway_id, state.version, def_hash, self.content_class, STATE_FORMAT,
                     state.status, 1 if state.escalated else 0, now, now, expires, len(state.audit), prev_hash,
                     self.codec.name, snapshot, snap_hash))
            else:
                conn.execute(
                    "UPDATE sessions SET lifecycle = ?, escalated = ?, updated_at = ?, event_count = ?,"
                    " head_hash = ?, snapshot = ?, snapshot_sha256 = ? WHERE session_id = ?",
                    (state.status, 1 if state.escalated else 0, now, len(state.audit), prev_hash, snapshot,
                     snap_hash, state.session_id))
            for values in new_rows:
                conn.execute("INSERT INTO session_events(session_id, seq, action, prev_hash, event_hash, payload)"
                             " VALUES (?, ?, ?, ?, ?, ?)", values)
            conn.execute("COMMIT")
        except SessionStoreError:
            _rollback(conn)
            raise
        except Exception as exc:  # sqlite errors, codec failures, interruptions
            _rollback(conn)
            raise SessionStoreError("The session could not be saved; the previously saved copy is unchanged.") \
                from exc

    # -- reading ------------------------------------------------------------------------
    def list_sessions(self) -> List[SessionSummary]:
        conn = self._require_conn()
        try:
            rows = conn.execute("SELECT * FROM sessions ORDER BY updated_at DESC, session_id").fetchall()
            return [self._summary(r) for r in rows]
        except _DB_ERRORS + (LookupError,) as exc:
            raise SessionStoreCorruptError("Saved sessions could not be listed.") from exc

    @staticmethod
    def _summary(r: sqlite3.Row) -> SessionSummary:
        return SessionSummary(r["session_id"], r["pathway_id"], r["pathway_version"], r["lifecycle"],
                              bool(r["escalated"]), r["created_at"], r["updated_at"], r["expires_at"],
                              r["event_count"])

    def load(self, session_id: str) -> LoadResult:
        conn = self._require_conn()
        try:
            row = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        except _DB_ERRORS:
            return LoadResult(LOAD_CORRUPT, "The saved session could not be read.")
        if row is None:
            return LoadResult(LOAD_BLOCKED, "That saved session does not exist (it may have expired or been deleted).")
        summary = self._summary(row)
        if row["codec"] != self.codec.name:
            return LoadResult(LOAD_BLOCKED, "The saved session uses a different storage codec.", summary=summary)
        try:
            events = self._verified_events(conn, session_id, row)
            snapshot = self.codec.decode(row["snapshot"])
            if hashlib.sha256(row["snapshot"]).hexdigest() != row["snapshot_sha256"]:
                raise SessionStoreCorruptError("snapshot hash mismatch")
            data = json.loads(snapshot.decode("utf-8"))
            if not isinstance(data, dict) or _canonical(data.get("audit")) != _canonical(events):
                raise SessionStoreCorruptError("snapshot does not match the event log")
            # The summary columns are not hash-covered: they must agree with the
            # verified snapshot, so a damaged row can never hide an escalation.
            if (row["pathway_id"], row["pathway_version"], row["lifecycle"], bool(row["escalated"])) != (
                    data.get("pathway_id"), data.get("version"), data.get("status"),
                    bool(data.get("active_escalations"))):
                raise SessionStoreCorruptError("session summary does not match the snapshot")
        except (SessionStoreCorruptError, TypeError) + _DB_ERRORS:
            return LoadResult(LOAD_CORRUPT, "The saved session failed its integrity check and cannot be opened. "
                                            "It was left unchanged.", summary=summary)
        if row["state_format"] != STATE_FORMAT or data.get("state_format") != STATE_FORMAT:
            return LoadResult(LOAD_BLOCKED, "The saved session was written in a different session format and "
                                            "cannot be opened by this build.", events=events, summary=summary)
        try:
            current_hash = self._definition_hash(row["pathway_id"], row["pathway_version"])
        except MenaMedicalError:
            current_hash = None
        if current_hash is None:
            return LoadResult(LOAD_BLOCKED, "The protocol version this session used is not available. The session "
                                            "is shown read-only and cannot be continued.", events=events,
                              summary=summary)
        if current_hash != row["definition_sha256"]:
            return LoadResult(LOAD_PROTOCOL_MISMATCH,
                              "The protocol content for this session's version differs from what it was recorded "
                              "against. It is shown read-only and is never re-evaluated against other content.",
                              events=events, summary=summary)
        try:
            state = self._engine.restore(data)
        except StateValidationError:
            return LoadResult(LOAD_CORRUPT, "The saved session failed validation and cannot be opened.",
                              events=events, summary=summary)
        if state.session_id != session_id:
            return LoadResult(LOAD_CORRUPT, "The saved session failed validation and cannot be opened.",
                              summary=summary)
        return LoadResult(LOAD_OK, "Saved session restored.", state=state, events=events, summary=summary)

    def _verified_events(self, conn: sqlite3.Connection, session_id: str, row: sqlite3.Row) -> List[Dict[str, Any]]:
        rows = conn.execute("SELECT seq, action, prev_hash, event_hash, payload FROM session_events"
                            " WHERE session_id = ? ORDER BY seq", (session_id,)).fetchall()
        prev = GENESIS_HASH
        out: List[Dict[str, Any]] = []
        for expected_seq, r in enumerate(rows, start=1):
            if r["seq"] != expected_seq or r["prev_hash"] != prev:
                raise SessionStoreCorruptError("event order is broken")
            if chain_hash(prev, session_id, r["seq"], r["payload"]) != r["event_hash"]:
                raise SessionStoreCorruptError("event hash mismatch")
            try:
                ev = json.loads(self.codec.decode(r["payload"]).decode("utf-8"))
            except (ValueError, UnicodeDecodeError, TypeError) as exc:
                raise SessionStoreCorruptError("event payload unreadable") from exc
            if not isinstance(ev, dict) or ev.get("seq") != expected_seq or ev.get("action") != r["action"]:
                raise SessionStoreCorruptError("event payload mismatch")
            out.append(ev)
            prev = r["event_hash"]
        if len(out) != row["event_count"] or prev != row["head_hash"]:
            raise SessionStoreCorruptError("event log is truncated or extended")
        return out

    # -- deletion and retention ----------------------------------------------------
    def delete(self, session_id: str) -> bool:
        return self._delete("DELETE FROM sessions WHERE session_id = ?", (session_id,)) > 0

    def delete_all(self) -> int:
        """Delete every saved session and every lifecycle note."""
        self._delete("DELETE FROM lifecycle_notes", (), compact=False)
        return self._delete("DELETE FROM sessions", ())

    def purge_expired(self) -> int:
        """Delete expired sessions and notes. Rows whose dates are unreadable or
        whose expiry lies further than the maximum retention after creation (for
        example a damaged date) are treated as expired, so damage can never
        extend retention."""
        now = _utc(self._now())
        bounded = ("expires_at <= ? OR julianday(expires_at) IS NULL OR julianday({created}) IS NULL"
                   " OR julianday(expires_at) - julianday({created}) > ?")
        args = (now, MAX_SESSION_RETENTION_DAYS + 1)
        self._delete("DELETE FROM lifecycle_notes WHERE " + bounded.format(created="recorded_at"), args,
                     compact=False)
        return self._delete("DELETE FROM sessions WHERE " + bounded.format(created="created_at"), args,
                            compact=False)

    # -- lifecycle notes (consent decisions; no personal data) --------------------------
    def record_lifecycle_note(self, kind: str) -> None:
        if kind not in NOTE_KINDS:
            raise SessionStoreError("Unknown lifecycle note.")
        conn = self._require_conn()
        now = self._now()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO lifecycle_notes(kind, mechanism, recorded_at, expires_at) VALUES (?, ?, ?, ?)",
                         (kind, NOTE_KINDS[kind], _utc(now), _utc(now + timedelta(days=self.retention_days))))
            conn.execute("COMMIT")
        except _DB_ERRORS as exc:
            _rollback(conn)
            raise SessionStoreError("The lifecycle note could not be recorded.") from exc

    def lifecycle_notes(self) -> List[Dict[str, str]]:
        conn = self._require_conn()
        try:
            rows = conn.execute("SELECT kind, mechanism, recorded_at, expires_at FROM lifecycle_notes"
                                " ORDER BY note_id").fetchall()
        except _DB_ERRORS as exc:
            raise SessionStoreCorruptError("Lifecycle notes could not be read.") from exc
        return [dict(r) for r in rows]

    def _delete(self, sql: str, args: Tuple, compact: bool = True) -> int:
        conn = self._require_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            n = conn.execute(sql, args).rowcount
            conn.execute("COMMIT")
        except _DB_ERRORS as exc:
            _rollback(conn)
            raise SessionStoreError("Saved sessions could not be deleted.") from exc
        if n and compact:
            self.compact()
        return n

    def compact(self) -> None:
        """Best effort: fold the WAL back into the main file, truncate it and
        rebuild the file so deleted pages are not kept. This is logical deletion;
        it cannot guarantee physical erasure on SSDs or in backups."""
        conn = self._require_conn()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("VACUUM")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except _DB_ERRORS as exc:
            raise SessionStoreError("Deleted sessions were removed but the store could not be compacted.") from exc

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise SessionStoreError("The session store is closed.")
        return self._conn


_EXPECTED_SCHEMA: Optional[frozenset] = None


def _schema_objects(conn: sqlite3.Connection) -> frozenset:
    return frozenset(tuple(r) for r in conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))


def _expected_schema() -> frozenset:
    """The exact schema objects (tables and append-only/in-order triggers) a
    store of this format must contain; a renamed column or a dropped trigger
    marks the file as damaged."""
    global _EXPECTED_SCHEMA
    if _EXPECTED_SCHEMA is None:
        mem = sqlite3.connect(":memory:")
        try:
            for stmt in _split_sql(_SCHEMA):
                mem.execute(stmt)
            _EXPECTED_SCHEMA = _schema_objects(mem)
        finally:
            mem.close()
    return _EXPECTED_SCHEMA


def _split_sql(script: str) -> List[str]:
    """Split the fixed schema script into statements with SQLite's own
    tokenizer (``sqlite3.complete_statement``), as the migrations do."""
    out, buf = [], ""
    for line in script.strip().splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        raise SessionStoreError("internal schema error")
    return out


def _rollback(conn: sqlite3.Connection) -> None:
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except _DB_ERRORS:
        pass
