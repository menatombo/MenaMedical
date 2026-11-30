import sqlite3
import unittest

from mena_medical.config import ContentGate
from mena_medical.content.repository import SEARCH_MODE_FALLBACK, SEARCH_MODE_FTS5, ContentRepository
from mena_medical.content.search import detect_fts5, fts_match_expression, like_patterns, tokenize
from mena_medical.db.connection import MEMORY, open_database
from mena_medical.db.fixtures import load_synthetic_fixtures
from mena_medical.db.migrations import migrate
from mena_medical.errors import ContentGateError, PathwayUnavailableError
from tests.helpers import FIXTURES

FAKE_CLINICAL_BODY = "FAKE CLINICAL-CLASS TEST ROW \u2014 NOT MEDICAL GUIDANCE. amber-lantern gatecheck"


def loaded_db():
    conn = open_database(MEMORY)
    migrate(conn)
    load_synthetic_fixtures(conn, FIXTURES / "synthetic_reference_fixtures.json",
                            FIXTURES / "synthetic_assessment_pathways.json")
    return conn


def add_fake_clinical_rows(conn):
    """Insert clearly fake clinical-class rows so gating can be tested. These
    rows are not medical content."""
    conn.execute("INSERT INTO content_releases VALUES ('test-clinical-release', 'clinical', 0, 'fake', '0',"
                 " 'candidate', 'now', NULL)")
    conn.execute("INSERT INTO sources(source_id, content_class, is_synthetic, title)"
                 " VALUES ('fake-src', 'clinical', 0, 'Fake source for gate tests')")
    cols = ("record_id, topic_id, release_id, content_class, is_synthetic, title, body, source_id,"
            " review_status, is_withdrawn, created_at, updated_at")
    for rid, status, withdrawn in (("fake.approved", "approved", 0), ("fake.draft", "draft", 0),
                                   ("fake.withdrawn", "withdrawn", 1)):
        conn.execute(f"INSERT INTO reference_records({cols}) VALUES (?, 'bleeding', 'test-clinical-release',"
                     " 'clinical', 0, ?, ?, 'fake-src', ?, ?, 'now', 'now')",
                     (rid, f"Fake clinical-class {status} row", FAKE_CLINICAL_BODY, status, withdrawn))


CLINICAL_GATE = ContentGate("clinical", "test-clinical-release", "test only")


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.conn = loaded_db()
        self.repo = ContentRepository(self.conn, ContentGate.synthetic())
        self.repo.rebuild_search_index()

    def tearDown(self):
        self.conn.close()

    def test_topics_and_records(self):
        topics = self.repo.list_topics()
        self.assertEqual(len(topics), 9)
        self.assertEqual(topics[0].title, "Bleeding")
        recs = self.repo.get_reference_records("burns")
        self.assertEqual([r.record_id for r in recs], ["synthetic.burns.01", "synthetic.burns.02"])
        self.assertTrue(all(r.is_synthetic and r.content_class == "synthetic" for r in recs))
        self.assertIsNotNone(self.repo.get_record("synthetic.cpr.02"))
        self.assertIsNone(self.repo.get_record("does-not-exist"))
        self.assertEqual(self.repo.get_reference_records("unknown_topic"), [])
        self.assertIsNone(self.repo.get_topic("unknown_topic"))

    def test_gate_object_required(self):
        with self.assertRaises(ContentGateError):
            ContentRepository(self.conn, None)


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.conn = loaded_db()

    def tearDown(self):
        self.conn.close()

    def repo(self, use_fts=None, gate=None):
        r = ContentRepository(self.conn, gate or ContentGate.synthetic(), use_fts=use_fts)
        r.rebuild_search_index()
        return r

    def _check_common(self, repo):
        res = repo.search("amber")
        self.assertEqual([x.record_id for x in res if x.kind == "record"], ["synthetic.bleeding.01"])
        res = repo.search("fracture")
        self.assertEqual(res[0].kind, "topic")
        self.assertEqual(res[0].topic_id, "broken_bones")
        self.assertEqual({x.topic_id for x in res}, {"broken_bones"})
        self.assertEqual(len([x for x in res if x.kind == "record"]), 2)
        self.assertEqual(repo.search(""), [])
        self.assertEqual(repo.search("   !!! "), [])
        self.assertEqual(repo.search("zzzz-no-match"), [])
        # Prefix matching on partial words, case-insensitive.
        self.assertTrue(any(x.record_id == "synthetic.choking.02" for x in repo.search("MARB")))
        # Hostile input is treated as plain words, never as SQL or FTS syntax.
        for hostile in ('"; DROP TABLE topics; --', "amber OR 1=1", "NEAR(amber cobalt)", "amber*\"",
                        "%_%", "\\", "a" * 5000, "' OR ''='"):
            repo.search(hostile)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0], 9)
        self.assertEqual(repo.search("%"), [])
        self.assertLessEqual(len(repo.search("synthetic", limit=3)), 3)

    def test_fts5_detection_reports_bool(self):
        self.assertIsInstance(detect_fts5(self.conn), bool)

    def test_fts5_detection_false_when_sqlite_refuses(self):
        class NoFts:
            def execute(self, *a):
                raise sqlite3.OperationalError("no such module: fts5")
        self.assertFalse(detect_fts5(NoFts()))

    def test_search_with_fts5_when_available(self):
        repo = self.repo()
        if not repo.fts_available:
            self.skipTest("SQLite build lacks FTS5")
        self.assertEqual(repo.search_mode, SEARCH_MODE_FTS5)
        self._check_common(repo)

    def test_search_fallback_forced(self):
        repo = self.repo(use_fts=False)
        self.assertEqual(repo.search_mode, SEARCH_MODE_FALLBACK)
        self._check_common(repo)

    def test_tokenizer_and_escaping(self):
        self.assertEqual(tokenize('Amber "lantern" amber'), ["amber", "lantern"])
        self.assertEqual(fts_match_expression(["a", "b"]), '"a"* AND "b"*')
        self.assertEqual(like_patterns(["50%_x"]), ["% 50\\%\\_x%"])
        self.assertEqual(tokenize("snake_case-word"), ["snake", "case", "word"])
        self.assertEqual(tokenize(None), [])
        self.assertLessEqual(len(tokenize(" ".join(f"w{i}" for i in range(50)))), 8)


class GatingTests(unittest.TestCase):
    def setUp(self):
        self.conn = loaded_db()
        add_fake_clinical_rows(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_synthetic_gate_never_returns_clinical_rows(self):
        for use_fts in (None, False):
            repo = ContentRepository(self.conn, ContentGate.synthetic(), use_fts=use_fts)
            repo.rebuild_search_index()
            recs = repo.get_reference_records("bleeding")
            self.assertEqual({r.content_class for r in recs}, {"synthetic"})
            self.assertIsNone(repo.get_record("fake.approved"))
            ids = {r.record_id for r in repo.search("gatecheck")}
            self.assertEqual(ids, set())
            self.assertTrue(all(r.record_id.startswith("synthetic.") for r in repo.search("amber")
                                if r.kind == "record"))

    def test_clinical_gate_returns_only_approved_pinned_clinical_rows(self):
        for use_fts in (None, False):
            repo = ContentRepository(self.conn, CLINICAL_GATE, use_fts=use_fts)
            repo.rebuild_search_index()
            recs = repo.get_reference_records("bleeding")
            self.assertEqual([r.record_id for r in recs], ["fake.approved"])
            self.assertIsNone(repo.get_record("synthetic.bleeding.01"))
            self.assertIsNone(repo.get_record("fake.draft"))
            self.assertIsNone(repo.get_record("fake.withdrawn"))
            self.assertEqual({r.record_id for r in repo.search("amber") if r.kind == "record"}, {"fake.approved"})
            with self.assertRaises(PathwayUnavailableError):
                repo.get_pathway("synthetic.robot_maintenance", "1.0.0-synthetic")

    def test_clinical_gate_with_other_release_sees_nothing(self):
        repo = ContentRepository(self.conn, ContentGate("clinical", "some-other-release", "test"))
        self.assertEqual(repo.get_reference_records("bleeding"), [])

    def test_clinical_gate_without_release_refused(self):
        repo = ContentRepository(self.conn, ContentGate("clinical", None, "test"))
        with self.assertRaises(ContentGateError):
            repo.get_reference_records("bleeding")

    def test_synthetic_gate_loads_synthetic_pathways(self):
        repo = ContentRepository(self.conn, ContentGate.synthetic())
        self.assertEqual(len(repo.list_pathways()), 2)
        p = repo.get_pathway("synthetic.robot_maintenance", "1.0.0-synthetic")
        self.assertTrue(p.is_synthetic)
        with self.assertRaises(PathwayUnavailableError):
            repo.get_pathway("synthetic.robot_maintenance", "9.9.9")
