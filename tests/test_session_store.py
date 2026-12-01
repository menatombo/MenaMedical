"""Optional session persistence: off by default, opt-in, transactional,
integrity-checked, never reinterpreted against other protocol content, and
deletable. Synthetic, nonmedical sessions only."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mena_medical.config import (DEFAULT_SESSION_RETENTION_DAYS, MAX_SESSION_RETENTION_DAYS, Settings,
                                 load_settings, parse_settings)
from mena_medical.errors import (SessionStoreCorruptError, SessionStoreError, SessionStoreIncompatibleError)
from mena_medical.services import AppServices
from mena_medical.sessions import (LOAD_BLOCKED, LOAD_CORRUPT, LOAD_OK, LOAD_PROTOCOL_MISMATCH, NULL_CODEC,
                                   SessionStore)
from mena_medical.sessions.store import STORE_FORMAT
from tests.helpers import REAL_ROOT, TempAppRoot, operator

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")
OP = operator()


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()
        self.svc = AppServices.create(self.tmp.paths())
        self.e = self.svc.engine
        self.path = self.svc.paths.session_database_file
        self.stores = []

    def tearDown(self):
        for s in self.stores:
            s.close()
        self.svc.close()
        self.tmp.cleanup()

    def open(self, create=True, **kw):
        kw.setdefault("now", None)
        store = SessionStore.open(self.path, self.e, self.svc.repository.pathway_definition_sha256,
                                  create=create, **kw)
        self.stores.append(store)
        return store

    def escalated(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 16)
        return self.e.acknowledge_escalation(s, "esc_beeps", OP)


class DefaultOffTests(Base):
    def test_persistence_off_by_default(self):
        self.assertFalse(Settings().session_persistence_enabled)
        self.assertFalse(parse_settings({}).session_persistence_enabled)
        shipped = load_settings(REAL_ROOT / "config" / "settings.json")
        self.assertFalse(shipped.session_persistence_enabled)
        self.assertFalse(self.svc.session_persistence_allowed)
        self.assertIsNone(self.svc.session_store)
        self.assertFalse(self.path.exists())
        self.assertIn("off", self.svc.status.session_persistence)
        self.assertFalse(self.svc.consent_required)  # config disables it: no prompt
        self.svc.accept_persistence_consent()  # cannot enable what the config disables
        self.assertIsNone(self.svc.session_store)
        self.assertFalse(self.path.exists())

    def test_open_without_create_never_creates(self):
        with self.assertRaises(SessionStoreError):
            self.open(create=False)
        self.assertFalse(self.path.exists())

    def test_settings_validation(self):
        self.assertTrue(parse_settings({"session_persistence_enabled": True}).session_persistence_enabled)
        for bad in ("true", 1, None):
            st = parse_settings({"session_persistence_enabled": bad})
            self.assertFalse(st.session_persistence_enabled, repr(bad))
            self.assertTrue(st.warnings)
        for bad in (0, MAX_SESSION_RETENTION_DAYS + 1, 10 ** 9, True, 3.5, "7"):
            st = parse_settings({"session_retention_days": bad})
            self.assertEqual(st.session_retention_days, DEFAULT_SESSION_RETENTION_DAYS, repr(bad))
        self.assertEqual(parse_settings({"session_retention_days": 3}).session_retention_days, 3)

    def test_retention_must_be_bounded(self):
        for days in (0, MAX_SESSION_RETENTION_DAYS + 1, True, None):
            with self.assertRaises(SessionStoreError):
                self.open(retention_days=days)
        self.assertFalse(self.path.exists())


class OptInTests(unittest.TestCase):
    def test_config_allows_and_operator_enables(self):
        tmp = TempAppRoot()
        try:
            (tmp.root / "config" / "settings.local.json").write_text(
                json.dumps({"session_persistence_enabled": True, "session_retention_days": 3}), encoding="utf-8")
            svc = AppServices.create(tmp.paths())
            try:
                self.assertTrue(svc.session_persistence_allowed)
                self.assertIsNone(svc.session_store)  # allowed is not enabled
                self.assertFalse(svc.paths.session_database_file.exists())
                self.assertIn("startup prompt", svc.status.session_persistence)
                self.assertTrue(svc.consent_required)
                msg = svc.accept_persistence_consent()
                self.assertIn("3 days", msg)
                self.assertTrue(svc.paths.session_database_file.exists())
                self.assertEqual(svc.paths.session_database_file.name, "sessions.sqlite3")
                self.assertNotEqual(svc.paths.session_database_file, svc.paths.database_file)
            finally:
                svc.close()
        finally:
            tmp.cleanup()


class RoundTripTests(Base):
    def test_save_and_restore_preserves_escalation_and_history(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        r = self.e.request_correction(s, "q_beeps", 3, "changed_circumstances", OP)
        store.save(r.state)
        res = store.load(s.session_id)
        self.assertEqual(res.status, LOAD_OK)
        self.assertFalse(res.read_only)
        st = res.state
        self.assertEqual(st.active_escalations, ["esc_beeps"])
        self.assertTrue(self.e.evaluate(st).escalated)
        self.assertEqual(self.e.evaluate(st).acknowledged_escalations, ("esc_beeps",))
        self.assertEqual(st.to_dict(), r.state.to_dict())
        actions = [ev["action"] for ev in res.events]
        for a in ("answer", "escalation_triggered", "escalation_acknowledged", "correct",
                  "correction_reevaluated"):
            self.assertIn(a, actions)
        original = [ev for ev in res.events if ev["action"] == "answer" and ev["question_id"] == "q_beeps"]
        self.assertEqual(original[0]["answer"], 16)  # original answer kept
        row = store._conn.execute("SELECT * FROM sessions").fetchone()
        self.assertEqual((row["pathway_id"], row["pathway_version"]), ROBOT)
        self.assertEqual(row["state_format"], 2)
        self.assertEqual(row["lifecycle"], "complete")  # c_end is a critical end point
        self.assertEqual(row["escalated"], 1)
        meta = dict(store._conn.execute("SELECT key, value FROM store_meta").fetchall())
        self.assertEqual(meta["store_format"], str(STORE_FORMAT))
        self.assertEqual(meta["codec"], NULL_CODEC.name)
        summ = store.list_sessions()[0]
        self.assertTrue(summ.escalated)

    def test_escalation_preserved_across_restart(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        store.close()
        self.svc.close()
        svc2 = AppServices.create(self.tmp.paths())
        try:
            st2 = SessionStore.open(self.path, svc2.engine, svc2.repository.pathway_definition_sha256)
            res = st2.load(s.session_id)
            self.assertEqual(res.status, LOAD_OK)
            self.assertTrue(svc2.engine.evaluate(res.state).escalated)
            self.assertEqual(res.state.current_node, "c_end")
            st2.close()
        finally:
            svc2.close()

    def test_save_refuses_invalid_or_rewritten_history(self):
        store = self.open()
        s = self.escalated()
        r = self.e.request_correction(s, "q_beeps", 3, "accidental_selection", OP)
        store.save(r.state)
        with self.assertRaises(SessionStoreError):
            store.save(s)  # shorter history: would rewrite stored events
        forged = self.e.start(*ROBOT)
        forged.session_id = s.session_id  # same id, different history
        with self.assertRaises(SessionStoreError):
            store.save(forged)
        bad = self.e.submit(self.e.start(*ROBOT), "q_power", "on")
        bad.answers["q_power"] = "off"  # inconsistent with its audit log
        with self.assertRaises(SessionStoreError):
            store.save(bad)
        self.assertEqual(store.load(s.session_id).state.to_dict(), r.state.to_dict())


class DuplicateAndOrderingTests(Base):
    def test_duplicate_events_prevented(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        store.save(s)  # idempotent: nothing appended twice
        n = store._conn.execute("SELECT COUNT(*) FROM session_events").fetchone()[0]
        self.assertEqual(n, len(s.audit))
        row = store._conn.execute("SELECT * FROM session_events WHERE seq = 2").fetchone()
        with self.assertRaises(sqlite3.IntegrityError):  # same (session_id, seq)
            store._conn.execute("INSERT INTO session_events VALUES (?, ?, ?, ?, ?, ?)",
                                (row["session_id"], 2, row["action"], row["prev_hash"], "f" * 64, row["payload"]))
        with self.assertRaises(sqlite3.IntegrityError):  # same event hash, next seq
            store._conn.execute("INSERT INTO session_events VALUES (?, ?, ?, ?, ?, ?)",
                                (row["session_id"], len(s.audit) + 1, row["action"], row["prev_hash"],
                                 row["event_hash"], row["payload"]))

    def test_out_of_order_and_updates_rejected(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        sid = s.session_id
        with self.assertRaises(sqlite3.IntegrityError):  # gap
            store._conn.execute("INSERT INTO session_events VALUES (?, ?, 'x', ?, ?, x'00')",
                                (sid, len(s.audit) + 2, "0" * 64, "e" * 64))
        with self.assertRaises(sqlite3.IntegrityError):  # append-only
            store._conn.execute("UPDATE session_events SET payload = x'00' WHERE session_id = ?", (sid,))

    def test_hash_chain_detects_tampering_and_truncation(self):
        base = self.path
        for tamper in ("payload", "truncate", "reorder", "snapshot"):
            self.path = base.with_name(f"sessions-{tamper}.sqlite3")  # fresh store per case
            store = self.open()
            s = self.escalated()
            store.save(s)
            c = store._conn
            c.execute("DROP TRIGGER IF EXISTS trg_session_events_append_only")
            c.execute("DROP TRIGGER IF EXISTS trg_session_events_in_order")
            if tamper == "payload":
                p = c.execute("SELECT payload FROM session_events WHERE seq = 3").fetchone()[0]
                c.execute("UPDATE session_events SET payload = ? WHERE seq = 3", (p.replace(b"16", b"12"),))
            elif tamper == "truncate":
                c.execute("DELETE FROM session_events WHERE seq = (SELECT MAX(seq) FROM session_events)")
            elif tamper == "reorder":
                c.execute("UPDATE session_events SET seq = seq + 100 WHERE seq = 2")
            else:
                c.execute("UPDATE sessions SET snapshot = replace(snapshot, 'esc_beeps', 'esc_xxxxx')")
            res = store.load(s.session_id)
            self.assertEqual(res.status, LOAD_CORRUPT, tamper)
            self.assertIsNone(res.state)
            store.close()
            # a store whose append-only/in-order safeguards were removed is refused on reopen
            with self.assertRaises(SessionStoreCorruptError):
                self.open(create=False)


class InterruptionTests(Base):
    def test_failure_mid_transaction_rolls_back(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        before = store.load(s.session_id).state.to_dict()
        r = self.e.request_correction(s, "q_beeps", 3, "accidental_selection", OP)

        class FailingCodec:
            name = NULL_CODEC.name
            protects_data = False
            calls = 0

            def encode(self, b):
                FailingCodec.calls += 1
                if FailingCodec.calls == 2:
                    raise OSError("simulated power loss during write")
                return b

            def decode(self, b):
                return b
        store.codec = FailingCodec()
        with self.assertRaises(SessionStoreError):
            store.save(r.state)
        store.codec = NULL_CODEC
        self.assertFalse(store._conn.in_transaction)
        after = store.load(s.session_id)
        self.assertEqual(after.status, LOAD_OK)
        self.assertEqual(after.state.to_dict(), before)
        n = store._conn.execute("SELECT COUNT(*) FROM session_events").fetchone()[0]
        self.assertEqual(n, len(s.audit))

    def test_crash_recovery_after_killed_writer(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        sid = s.session_id
        store.close()
        # A separate process starts a write transaction, appends rows and dies
        # without committing (simulating a crash or power loss mid-write).
        code = (
            "import os, sqlite3, sys\n"
            "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
            "c.execute('PRAGMA journal_mode=WAL')\n"
            "c.execute('BEGIN IMMEDIATE')\n"
            "c.execute(\"UPDATE sessions SET event_count = 99, head_hash = 'x'\")\n"
            "c.execute(\"INSERT INTO session_events VALUES (?, ?, 'answer', 'p', 'h', x'00')\", (sys.argv[2], "
            + str(len(s.audit) + 1) + "))\n"
            "os._exit(1)\n")
        out = subprocess.run([sys.executable, "-c", code, str(self.path), sid], capture_output=True, timeout=60)
        self.assertEqual(out.returncode, 1, out.stderr)
        store2 = self.open(create=False)
        self.assertEqual(store2._conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        res = store2.load(sid)
        self.assertEqual(res.status, LOAD_OK)
        self.assertEqual(res.state.to_dict(), s.to_dict())
        self.assertTrue(self.e.evaluate(res.state).escalated)


class CorruptAndIncompatibleTests(Base):
    def test_corrupted_file_left_untouched(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(b"this is not a database" * 100)
        digest = file_sha(self.path)
        with self.assertRaises(SessionStoreCorruptError):
            self.open(create=False)
        with self.assertRaises(SessionStoreCorruptError):
            self.open(create=True)
        self.assertEqual(file_sha(self.path), digest)

    def test_foreign_sqlite_file_rejected(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(str(self.path))
        c.execute("CREATE TABLE other(x)")
        c.commit()
        c.close()
        digest = file_sha(self.path)
        with self.assertRaises(SessionStoreCorruptError):
            self.open()
        self.assertEqual(file_sha(self.path), digest)

    def test_incompatible_storage_format_blocked(self):
        store = self.open()
        store.save(self.escalated())
        store._conn.execute("UPDATE store_meta SET value = '99' WHERE key = 'store_format'")
        store.close()
        digest = file_sha(self.path)
        with self.assertRaises(SessionStoreIncompatibleError):
            self.open(create=False)
        self.assertEqual(file_sha(self.path), digest)

    def test_older_format_store_reported_incompatible_not_damaged(self):
        # A store shaped like format 1 (no lifecycle_notes table) must be reported as
        # written by another version, and left untouched.
        store = self.open()
        store.save(self.escalated())
        store._conn.execute("DROP TABLE lifecycle_notes")
        store._conn.execute("UPDATE store_meta SET value = '1' WHERE key = 'store_format'")
        store.close()
        digest = file_sha(self.path)
        with self.assertRaises(SessionStoreIncompatibleError) as ctx:
            self.open(create=False)
        self.assertIn("storage format 1", str(ctx.exception))
        self.assertEqual(file_sha(self.path), digest)

    def test_codec_mismatch_blocked(self):
        self.open().close()

        class OtherCodec:
            name = "future-codec"
            protects_data = True

            def encode(self, b):
                return b

            def decode(self, b):
                return b
        with self.assertRaises(SessionStoreIncompatibleError):
            self.open(create=False, codec=OtherCodec())

    def test_null_codec_refused_for_non_synthetic_content(self):
        with self.assertRaises(SessionStoreIncompatibleError):
            self.open(content_class="clinical")
        self.assertFalse(self.path.exists())

    def test_incompatible_session_state_format_blocked(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        store._conn.execute("UPDATE sessions SET state_format = 1")
        res = store.load(s.session_id)
        self.assertEqual(res.status, LOAD_BLOCKED)
        self.assertIsNone(res.state)
        self.assertTrue(res.read_only)

    def test_housekeeping_reports_damaged_store_and_leaves_it(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(b"garbage" * 50)
        digest = file_sha(self.path)
        svc = AppServices.create(self.tmp.paths())
        try:
            self.assertTrue(any("Saved sessions are unavailable" in w for w in svc.status.warnings))
        finally:
            svc.close()
        self.assertEqual(file_sha(self.path), digest)


class ProtocolMismatchTests(Base):
    def test_changed_protocol_content_opens_read_only(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        self.svc.conn.execute("UPDATE assessment_pathways SET definition_sha256 = 'changed' WHERE pathway_id = ?",
                              (ROBOT[0],))
        res = store.load(s.session_id)
        self.assertEqual(res.status, LOAD_PROTOCOL_MISMATCH)
        self.assertTrue(res.read_only)
        self.assertIsNone(res.state)  # never reinterpreted against other content
        self.assertIn("escalation_triggered", [ev["action"] for ev in res.events])
        self.assertIn("read-only", res.message)
        with self.assertRaises(SessionStoreError):
            store.save(s)  # and never re-saved against the changed content

    def test_unavailable_protocol_version_blocked(self):
        store = self.open()
        s = self.escalated()
        store.save(s)
        store._definition_hash = lambda pathway_id, version: None  # version no longer shipped
        res = store.load(s.session_id)
        self.assertEqual(res.status, LOAD_BLOCKED)
        self.assertIsNone(res.state)
        self.assertIn("escalation_triggered", [ev["action"] for ev in res.events])

    def test_edited_summary_row_is_corrupt_not_trusted(self):
        # Summary columns are not hash-covered; edits must never hide an escalation.
        store = self.open()
        s = self.escalated()
        store.save(s)
        for sql in ("UPDATE sessions SET pathway_version = '9.9.9-synthetic'", "UPDATE sessions SET escalated = 0"):
            store._conn.execute("DROP TRIGGER IF EXISTS trg_session_events_append_only")
            store.save(s)
            store._conn.execute(sql)
            res = store.load(s.session_id)
            self.assertEqual(res.status, LOAD_CORRUPT, sql)
            self.assertIsNone(res.state)
            store._conn.execute("DELETE FROM sessions")


class DeletionAndRetentionTests(Base):
    def test_delete_one_and_delete_all(self):
        store = self.open()
        a, b = self.escalated(), self.escalated()
        store.save(a)
        store.save(b)
        self.assertTrue(store.delete(a.session_id))
        self.assertFalse(store.delete(a.session_id))
        self.assertEqual([x.session_id for x in store.list_sessions()], [b.session_id])
        self.assertEqual(store._conn.execute("SELECT COUNT(*) FROM session_events WHERE session_id = ?",
                                             (a.session_id,)).fetchone()[0], 0)
        self.assertEqual(store.delete_all(), 1)
        self.assertEqual(store.list_sessions(), [])
        self.assertEqual(store._conn.execute("SELECT COUNT(*) FROM session_events").fetchone()[0], 0)
        store.close()
        # logical deletion + compaction: the ids are no longer in the main file or WAL
        for f in (self.path, Path(str(self.path) + "-wal")):
            if f.exists():
                data = f.read_bytes()
                self.assertNotIn(a.session_id.encode(), data, f.name)
                self.assertNotIn(b.session_id.encode(), data, f.name)

    def test_expired_sessions_are_purged(self):
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        store = self.open(retention_days=2, now=lambda: t0)
        s = self.escalated()
        store.save(s)
        store.close()
        store2 = self.open(create=False, retention_days=2, now=lambda: t0 + timedelta(days=1))
        self.assertEqual(len(store2.list_sessions()), 1)
        store2.close()
        store3 = self.open(create=False, retention_days=2, now=lambda: t0 + timedelta(days=2, seconds=1))
        self.assertEqual(store3.list_sessions(), [])
        self.assertEqual(store3.load(s.session_id).status, LOAD_BLOCKED)

    def test_retention_is_fixed_from_creation(self):
        t = {"now": datetime(2026, 1, 1, tzinfo=timezone.utc)}
        store = self.open(retention_days=2, now=lambda: t["now"])
        s = self.escalated()
        store.save(s)
        t["now"] += timedelta(days=1)
        store.save(self.e.reassess(s, {"q_power": "flickering"}))  # activity does not extend retention
        self.assertEqual(store.list_sessions()[0].expires_at, "2026-01-03T00:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
