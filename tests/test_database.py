import sqlite3
import tempfile
import unittest
from pathlib import Path

from mena_medical.db.connection import MEMORY, foreign_key_violations, open_database
from mena_medical.db.migrations import current_version, discover_migrations, latest_version, migrate
from mena_medical.errors import KnowledgeStoreError, SchemaVersionError

EXPECTED_TABLES = {
    "schema_migrations", "content_releases", "sources", "categories", "topics", "reference_records",
    "content_revisions", "reviewers", "clinical_reviews", "content_withdrawals", "assessment_pathways",
    "assessment_nodes", "assessment_options", "assessment_transitions", "assessment_escalations",
    "reference_search_text", "app_metadata",
}


def tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


class DatabaseInitTests(unittest.TestCase):
    def test_fresh_memory_database_migrates_to_latest(self):
        conn = open_database(MEMORY)
        applied = migrate(conn)
        self.assertEqual(applied, list(range(1, latest_version() + 1)))
        self.assertEqual(current_version(conn), latest_version())
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], latest_version())
        self.assertTrue(EXPECTED_TABLES.issubset(tables(conn)))
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(foreign_key_violations(conn), 0)
        conn.close()

    def test_migration_is_idempotent_and_persists_on_disk(self):
        with tempfile.TemporaryDirectory(prefix="db dir ") as d:
            path = Path(d) / "nested folder" / "test.sqlite3"
            conn = open_database(path)
            migrate(conn)
            conn.close()
            conn = open_database(path, create=False)
            self.assertEqual(migrate(conn), [])
            self.assertEqual(current_version(conn), latest_version())
            rows = conn.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall()
            self.assertEqual([r[0] for r in rows], list(range(1, latest_version() + 1)))
            conn.close()

    def test_partial_upgrade_from_v1(self):
        conn = open_database(MEMORY)
        with tempfile.TemporaryDirectory() as d:
            only_first = Path(d)
            first = discover_migrations()[0]
            (only_first / first.path.name).write_text(first.sql(), encoding="utf-8")
            self.assertEqual(migrate(conn, only_first), [1])
        self.assertEqual(current_version(conn), 1)
        self.assertNotIn("reference_search_text", tables(conn))
        self.assertEqual(migrate(conn), list(range(2, latest_version() + 1)))
        self.assertIn("reference_search_text", tables(conn))

    def test_newer_schema_is_refused_without_modification(self):
        conn = open_database(MEMORY)
        migrate(conn)
        future = latest_version() + 5
        conn.execute("INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, 'future', 'x')",
                     (future,))
        conn.execute(f"PRAGMA user_version = {future}")
        with self.assertRaises(SchemaVersionError):
            migrate(conn)
        self.assertEqual(current_version(conn), future)

    def test_disagreeing_version_markers_detected(self):
        conn = open_database(MEMORY)
        migrate(conn)
        conn.execute("PRAGMA user_version = 99")
        with self.assertRaises(SchemaVersionError):
            current_version(conn)

    def test_non_contiguous_migrations_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0001_a.sql").write_text("CREATE TABLE a(x)", encoding="utf-8")
            (Path(d) / "0003_c.sql").write_text("CREATE TABLE c(x)", encoding="utf-8")
            with self.assertRaises(SchemaVersionError):
                discover_migrations(Path(d))

    def test_missing_migrations_dir(self):
        with self.assertRaises(SchemaVersionError):
            discover_migrations(Path(tempfile.gettempdir()) / "definitely-missing-mena-migrations")

    def test_failed_migration_rolls_back(self):
        conn = open_database(MEMORY)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0001_bad.sql").write_text("CREATE TABLE ok_table(x);\nCREATE TABLE ok_table(y);",
                                                   encoding="utf-8")
            with self.assertRaises(sqlite3.Error):
                migrate(conn, Path(d))
        self.assertNotIn("ok_table", tables(conn))
        self.assertEqual(current_version(conn), 0)

    def test_schema_constraints_block_approved_synthetic_content(self):
        conn = open_database(MEMORY)
        migrate(conn)
        conn.execute("INSERT INTO content_releases VALUES ('r', 'synthetic', 1, 'l', 'v', 'draft', 'now', NULL)")
        conn.execute("INSERT INTO sources(source_id, content_class, is_synthetic, title)"
                     " VALUES ('s', 'synthetic', 1, 't')")
        conn.execute("INSERT INTO categories VALUES ('c', 'C', 1)")
        conn.execute("INSERT INTO topics VALUES ('t', 'c', 'T', '', 1, 0)")
        insert = ("INSERT INTO reference_records(record_id, topic_id, release_id, content_class, is_synthetic,"
                  " title, body, source_id, review_status, is_withdrawn, created_at, updated_at)"
                  " VALUES (?, 't', 'r', ?, ?, 'x', 'y', 's', ?, ?, 'now', 'now')")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(insert, ("a", "synthetic", 1, "approved", 0))
        with self.assertRaises(sqlite3.IntegrityError):  # class/flag disagreement
            conn.execute(insert, ("b", "synthetic", 0, "draft", 0))
        with self.assertRaises(sqlite3.IntegrityError):  # withdrawn flag must match status
            conn.execute(insert, ("c", "synthetic", 1, "withdrawn", 0))
        with self.assertRaises(sqlite3.IntegrityError):  # FK: unknown topic
            conn.execute(insert.replace("'t', 'r'", "'nope', 'r'"), ("d", "synthetic", 1, "draft", 0))
        conn.execute(insert, ("ok", "synthetic", 1, "draft", 0))


class CorruptDatabaseTests(unittest.TestCase):
    def test_garbage_file_raises_knowledge_store_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "broken.sqlite3"
            path.write_bytes(b"this is not a sqlite database" * 200)
            with self.assertRaises(KnowledgeStoreError):
                open_database(path)
            self.assertTrue(path.exists(), "damaged files must not be deleted")

    def test_missing_file_without_create(self):
        with self.assertRaises(KnowledgeStoreError):
            open_database(Path(tempfile.gettempdir()) / "no such mena db.sqlite3", create=False)
