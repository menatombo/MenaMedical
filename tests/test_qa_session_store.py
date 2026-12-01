"""QA pass for the optional session store: seeded fuzzing with corrupt bytes
and truncated files, concurrent and double-instance access, and migration /
re-run idempotency of both databases. Synthetic content only."""

import hashlib
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from mena_medical.db.connection import MEMORY, open_database
from mena_medical.db.fixtures import load_synthetic_fixtures
from mena_medical.db.migrations import latest_version, migrate
from mena_medical.errors import SessionStoreCorruptError, SessionStoreError
from mena_medical.services import AppServices
from mena_medical.sessions import LOAD_OK, SessionStore
from tests.helpers import FIXTURES, REAL_ROOT, TempAppRoot, operator

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")
OP = operator()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class StoreBase(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()
        self.svc = AppServices.create(self.tmp.paths())
        self.e = self.svc.engine
        self.path = self.svc.paths.session_database_file
        self.work = Path(tempfile.mkdtemp(prefix="mena qa store "))

    def tearDown(self):
        self.svc.close()
        self.tmp.cleanup()
        shutil.rmtree(self.work, ignore_errors=True)

    def open(self, path=None, create=True, **kw):
        return SessionStore.open(path or self.path, self.e, self.svc.repository.pathway_definition_sha256,
                                 create=create, **kw)

    def sample_states(self):
        e = self.e
        a = e.submit(e.submit(e.start(*ROBOT), "q_power", "on"), "q_beeps", 16)
        a = e.acknowledge_escalation(a, "esc_beeps", OP)
        b = e.request_correction(a, "q_beeps", 3, "accidental_selection", OP).state
        c = e.submit(e.start(*PLANT), "q_soil", "soggy")
        d = e.reassess(e.submit(e.start(*ROBOT), "q_power", "on"), {"q_power": "off"})
        return [a, b, c, d]


class FuzzTests(StoreBase):
    """Every mutation must end in an explicit error or a non-OK load result,
    or in a load that is byte-for-byte the original state. Nothing else may
    raise, and a store that refuses to open is left untouched."""

    def build_golden(self):
        store = self.open()
        states = self.sample_states()
        for st in states:
            store.save(st)
        store.close()
        for suffix in ("-wal", "-shm"):
            self.assertFalse(Path(str(self.path) + suffix).exists(), "WAL must be folded back on close")
        return self.path.read_bytes(), {st.session_id: st.to_dict() for st in states}

    def check_candidate(self, data, originals, label):
        cand = self.work / f"{label}.sqlite3"
        cand.write_bytes(data)
        before = sha(cand)
        try:
            store = self.open(cand, create=False)
        except SessionStoreError:
            self.assertEqual(sha(cand), before, f"{label}: refused store was modified")
            return "refused"
        except Exception as exc:  # pragma: no cover - would be a defect
            self.fail(f"{label}: unexpected {type(exc).__name__}: {exc}")
        outcome = "opened"
        try:
            try:
                ids = {s.session_id for s in store.list_sessions()}
            except SessionStoreError:
                ids = set()
            for sid, original in originals.items():
                res = store.load(sid)
                if res.status == LOAD_OK:
                    self.assertEqual(res.state.to_dict(), original, f"{label}: altered state loaded as OK")
                else:
                    self.assertIsNone(res.state, label)
                    outcome = "detected"
            self.assertLessEqual(ids, set(originals) | ids)
        except SessionStoreError:
            outcome = "detected"
        except Exception as exc:  # pragma: no cover
            self.fail(f"{label}: unexpected {type(exc).__name__}: {exc}")
        finally:
            store.close()
        return outcome

    def test_random_byte_corruption(self):
        golden, originals = self.build_golden()
        rng = random.Random(20261130)
        outcomes = {}
        for i in range(150):
            data = bytearray(golden)
            for _ in range(rng.randint(1, 12)):
                pos = rng.randrange(len(data))
                data[pos] = rng.randrange(256)
            o = self.check_candidate(bytes(data), originals, f"flip{i}")
            outcomes[o] = outcomes.get(o, 0) + 1
        self.assertGreater(outcomes.get("refused", 0) + outcomes.get("detected", 0), 0, outcomes)

    def test_page_level_damage(self):
        golden, originals = self.build_golden()
        page = 4096
        rng = random.Random(7)
        for i in range(max(1, len(golden) // page)):
            data = bytearray(golden)
            start = i * page
            data[start:start + page] = bytes(rng.randrange(256) for _ in range(min(page, len(golden) - start)))
            self.check_candidate(bytes(data), originals, f"page{i}")

    def test_truncated_files(self):
        golden, originals = self.build_golden()
        rng = random.Random(11)
        cuts = sorted({0, 1, 50, 99, 100, 101, 512, len(golden) // 2, len(golden) - 1,
                       *[rng.randrange(len(golden)) for _ in range(30)]})
        for cut in cuts:
            o = self.check_candidate(golden[:cut], originals, f"cut{cut}")
            if cut < 100:  # shorter than the SQLite header
                self.assertEqual(o, "refused", cut)

    def test_appended_garbage_and_empty_file(self):
        golden, originals = self.build_golden()
        self.check_candidate(golden + b"\x00garbage" * 100, originals, "appended")
        self.assertEqual(self.check_candidate(b"", originals, "empty"), "refused")
        self.assertEqual(self.check_candidate(b"SQLite format 3\x00" + b"\xff" * 84, originals, "header"),
                         "refused")


class ConcurrencyTests(StoreBase):
    def test_two_instances_share_one_store(self):
        a, b = self.open(), self.open()
        try:
            s1, s2, s3, s4 = self.sample_states()
            a.save(s1)
            b.save(s3)
            self.assertEqual({x.session_id for x in a.list_sessions()}, {s1.session_id, s3.session_id})
            self.assertEqual(b.load(s1.session_id).status, LOAD_OK)
            # a stale or divergent writer can never rewrite history
            a.save(s2)  # s2 extends s1
            with self.assertRaises(SessionStoreError):
                b.save(s1)  # shorter: would truncate the stored history
            divergent = self.e.reassess(s1, {"q_beeps": 2})
            with self.assertRaises(SessionStoreError):
                b.save(divergent)
            self.assertEqual(a.load(s1.session_id).state.to_dict(), s2.to_dict())
        finally:
            a.close()
            b.close()

    def test_lock_contention_fails_cleanly_then_succeeds(self):
        a = self.open()
        b = self.open(busy_timeout=0.2)
        try:
            st = self.sample_states()[0]
            a._conn.execute("BEGIN IMMEDIATE")  # another instance holds the write lock
            with self.assertRaises(SessionStoreError):
                b.save(st)
            a._conn.execute("ROLLBACK")
            b.save(st)
            self.assertEqual(a.load(st.session_id).status, LOAD_OK)
        finally:
            a.close()
            b.close()

    def test_threads_saving_concurrently(self):
        states = [self.e.submit(self.e.start(*PLANT), "q_soil", "soggy") for _ in range(12)]
        errors = []

        def worker(chunk):
            # Each thread acts as its own app instance: own knowledge connection,
            # own engine, own session-store connection (SQLite connections are
            # not shared across threads).
            svc = AppServices.create(self.tmp.paths(), force_memory=True)
            store = None
            try:
                store = SessionStore.open(self.path, svc.engine, svc.repository.pathway_definition_sha256,
                                          create=True, busy_timeout=30)
                for st in chunk:
                    store.save(st)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)
            finally:
                if store is not None:
                    store.close()
                svc.close()
        threads = [threading.Thread(target=worker, args=(states[i::3],)) for i in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        store = self.open(create=False)
        try:
            self.assertEqual(len(store.list_sessions()), 12)
            self.assertEqual(store._conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            store.close()

    def test_two_processes_create_and_write_simultaneously(self):
        code = (
            "import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from pathlib import Path\n"
            "from mena_medical.config import ContentGate\n"
            "from mena_medical.content.repository import ContentRepository\n"
            "from mena_medical.db.connection import MEMORY, open_database\n"
            "from mena_medical.db.fixtures import load_synthetic_fixtures\n"
            "from mena_medical.db.migrations import migrate\n"
            "from mena_medical.assessment.engine import AssessmentEngine\n"
            "from mena_medical.sessions import SessionStore\n"
            "root = Path(sys.argv[1]); fx = root / 'knowledge' / 'fixtures'\n"
            "c = open_database(MEMORY); migrate(c)\n"
            "load_synthetic_fixtures(c, fx / 'synthetic_reference_fixtures.json',"
            " fx / 'synthetic_assessment_pathways.json', links_file=fx / 'synthetic_reference_links.json')\n"
            "repo = ContentRepository(c, ContentGate.synthetic())\n"
            "e = AssessmentEngine(repo.load_pathway_for_engine, repo.pathway_status)\n"
            "s = SessionStore.open(Path(sys.argv[2]), e, repo.pathway_definition_sha256, create=True,"
            " busy_timeout=30)\n"
            "for _ in range(10):\n"
            "    st = e.submit(e.start('synthetic.houseplant_watering', '1.0.0-synthetic'), 'q_soil', 'soggy')\n"
            "    s.save(st)\n"
            "s.close()\n")
        target = self.work / "shared sessions.sqlite3"
        procs = [subprocess.Popen([sys.executable, "-B", "-c", code, str(REAL_ROOT), str(target)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err.decode(errors="replace"))
        store = self.open(target, create=False)
        try:
            sessions = store.list_sessions()
            self.assertEqual(len(sessions), 20)
            for summ in sessions:
                res = store.load(summ.session_id)
                self.assertEqual(res.status, LOAD_OK)
                self.assertIn("esc_soggy", res.state.active_escalations)
        finally:
            store.close()

    def test_double_app_instance_with_consent(self):
        import json
        (self.tmp.root / "config" / "settings.local.json").write_text(
            json.dumps({"session_persistence_enabled": True}), encoding="utf-8")
        one, two = AppServices.create(self.tmp.paths()), AppServices.create(self.tmp.paths())
        try:
            one.accept_persistence_consent()
            two.accept_persistence_consent()
            self.assertIsNotNone(one.session_store)
            self.assertIsNotNone(two.session_store)
            st1 = one.engine.submit(one.engine.start(*PLANT), "q_soil", "soggy")
            st2 = two.engine.submit(two.engine.start(*PLANT), "q_soil", "soggy")
            one.session_store.save(st1)
            two.session_store.save(st2)
            self.assertEqual(len(one.session_store.list_sessions()), 2)
            third = AppServices.create(self.tmp.paths())  # startup housekeeping while both are open
            third.close()
            self.assertEqual(two.session_store.load(st1.session_id).status, LOAD_OK)
            self.assertEqual(len(one.session_store.lifecycle_notes()), 2)
        finally:
            one.close()
            two.close()


class MigrationIdempotencyTests(StoreBase):
    @staticmethod
    def schema_dump(conn):
        return sorted(tuple(r) for r in conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master"))

    def test_knowledge_db_from_empty_and_rerun(self):
        db = self.work / "knowledge.sqlite3"
        conn = open_database(db)
        try:
            applied = migrate(conn)
            self.assertEqual(applied[-1], latest_version())
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], latest_version())
            dump = self.schema_dump(conn)
            self.assertEqual(migrate(conn), [])
            self.assertEqual(self.schema_dump(conn), dump)
            args = (FIXTURES / "synthetic_reference_fixtures.json", FIXTURES / "synthetic_assessment_pathways.json")
            links = FIXTURES / "synthetic_reference_links.json"
            self.assertTrue(load_synthetic_fixtures(conn, *args, links_file=links))
            counts = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("reference_records", "assessment_pathways")]
            self.assertFalse(load_synthetic_fixtures(conn, *args, links_file=links))
            self.assertTrue(load_synthetic_fixtures(conn, *args, links_file=links, force=True))
            self.assertEqual([conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                              for t in ("reference_records", "assessment_pathways")], counts)
        finally:
            conn.close()
        conn = open_database(db)  # reopening a migrated file applies nothing
        try:
            self.assertEqual(migrate(conn), [])
        finally:
            conn.close()

    def test_app_startup_twice_on_same_data_dir(self):
        first = AppServices.create(self.tmp.paths())
        first.close()
        second = AppServices.create(self.tmp.paths())
        try:
            self.assertTrue(second.status.reference_ready)
            self.assertEqual(second.status.database_location, "file")
        finally:
            second.close()

    def test_session_store_create_from_empty_and_reopen(self):
        store = self.open()
        meta = dict(store._conn.execute("SELECT key, value FROM store_meta").fetchall())
        dump = self.schema_dump(store._conn)
        store.close()
        for _ in range(3):
            again = self.open(create=True)  # re-running creation on an existing store changes nothing
            self.assertEqual(dict(again._conn.execute("SELECT key, value FROM store_meta").fetchall()), meta)
            self.assertEqual(self.schema_dump(again._conn), dump)
            again.close()

    def test_zero_byte_store_is_refused_not_overwritten(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(b"")
        with self.assertRaises(SessionStoreCorruptError):
            self.open(create=True)
        self.assertEqual(self.path.read_bytes(), b"")

    def test_memory_knowledge_db_matches_file_schema(self):
        mem = open_database(MEMORY)
        disk = open_database(self.work / "k2.sqlite3")
        try:
            migrate(mem)
            migrate(disk)
            self.assertEqual(self.schema_dump(mem), self.schema_dump(disk))
        finally:
            mem.close()
            disk.close()


if __name__ == "__main__":
    unittest.main()
