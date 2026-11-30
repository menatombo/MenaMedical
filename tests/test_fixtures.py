import copy
import json
import tempfile
import unittest
from pathlib import Path

from mena_medical.db.connection import MEMORY, open_database
from mena_medical.db.fixtures import (SYNTHETIC_MARKER, load_synthetic_fixtures, validate_pathway_fixtures,
                                      validate_reference_fixtures)
from mena_medical.db.migrations import migrate
from mena_medical.errors import FixtureError
from tests.helpers import FIXTURES, load_json

REF = FIXTURES / "synthetic_reference_fixtures.json"
PATHS = FIXTURES / "synthetic_assessment_pathways.json"
TOPICS = ["Bleeding", "Burns", "Broken bones", "Sprains", "Choking", "CPR", "Poisoning",
          "Allergic reactions", "Head injuries"]


def fresh_db():
    conn = open_database(MEMORY)
    migrate(conn)
    return conn


class FixtureLoadingTests(unittest.TestCase):
    def test_shipped_fixtures_load(self):
        conn = fresh_db()
        self.assertTrue(load_synthetic_fixtures(conn, REF, PATHS))
        titles = [r[0] for r in conn.execute("SELECT title FROM topics ORDER BY sort_order")]
        self.assertEqual(titles, TOPICS)
        n = conn.execute("SELECT COUNT(*) FROM reference_records").fetchone()[0]
        self.assertEqual(n, 18)
        bad = conn.execute("SELECT COUNT(*) FROM reference_records WHERE content_class <> 'synthetic'"
                           " OR is_synthetic <> 1 OR review_status <> 'draft'").fetchone()[0]
        self.assertEqual(bad, 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM content_revisions").fetchone()[0], 18)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM assessment_pathways WHERE is_synthetic = 1")
                         .fetchone()[0], 2)
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_every_record_is_marked_synthetic(self):
        data = load_json("synthetic_reference_fixtures.json")
        for r in data["records"]:
            self.assertTrue(r["body"].startswith(SYNTHETIC_MARKER))
            self.assertTrue(r["title"].startswith("[SYNTHETIC]"))
            self.assertIn("no instructions", r["body"])

    def test_reload_is_skipped_when_unchanged_and_forced_reload_works(self):
        conn = fresh_db()
        self.assertTrue(load_synthetic_fixtures(conn, REF, PATHS))
        self.assertFalse(load_synthetic_fixtures(conn, REF, PATHS))
        self.assertTrue(load_synthetic_fixtures(conn, REF, PATHS, force=True))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM reference_records").fetchone()[0], 18)

    def _write(self, d, data):
        p = Path(d) / "fixture.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def test_rejects_non_synthetic_declaration(self):
        data = load_json("synthetic_reference_fixtures.json")
        for mutate in (lambda x: x.update(content_class="clinical"), lambda x: x.update(is_synthetic=False),
                       lambda x: x.update(is_synthetic="true"), lambda x: x.update(notice="plain notice")):
            d = copy.deepcopy(data)
            mutate(d)
            with self.assertRaises(FixtureError):
                validate_reference_fixtures(d)

    def test_rejects_record_without_marker_or_unknown_fields(self):
        data = load_json("synthetic_reference_fixtures.json")
        d = copy.deepcopy(data)
        d["records"][0]["body"] = "Ordinary text without the marker."
        with self.assertRaises(FixtureError):
            validate_reference_fixtures(d)
        d = copy.deepcopy(data)
        d["records"][0]["review_status"] = "approved"
        with self.assertRaises(FixtureError):
            validate_reference_fixtures(d)
        d = copy.deepcopy(data)
        d["records"][0]["topic_id"] = "not_a_topic"
        with self.assertRaises(FixtureError):
            validate_reference_fixtures(d)

    def test_rejects_invalid_pathway_fixture(self):
        data = load_json("synthetic_assessment_pathways.json")
        d = copy.deepcopy(data)
        d["pathways"][0]["start"] = "missing_node"
        with self.assertRaises(FixtureError):
            validate_pathway_fixtures(d)
        d = copy.deepcopy(data)
        d["pathways"][0]["title"] = "Untagged title"
        with self.assertRaises(FixtureError):
            validate_pathway_fixtures(d)

    def test_missing_malformed_and_oversized_files(self):
        conn = fresh_db()
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FixtureError):
                load_synthetic_fixtures(conn, Path(d) / "missing.json", PATHS)
            bad = Path(d) / "bad.json"
            bad.write_text("{", encoding="utf-8")
            with self.assertRaises(FixtureError):
                load_synthetic_fixtures(conn, bad, PATHS)
            big = Path(d) / "big.json"
            big.write_bytes(b" " * (3 * 1024 * 1024))
            with self.assertRaises(FixtureError):
                load_synthetic_fixtures(conn, big, PATHS)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM reference_records").fetchone()[0], 0)

    def test_failed_import_leaves_previous_data_intact(self):
        conn = fresh_db()
        load_synthetic_fixtures(conn, REF, PATHS)
        data = load_json("synthetic_reference_fixtures.json")
        data["records"].append(dict(data["records"][0]))  # duplicate id -> validation error
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FixtureError):
                load_synthetic_fixtures(conn, self._write(d, data), PATHS, force=True)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM reference_records").fetchone()[0], 18)
