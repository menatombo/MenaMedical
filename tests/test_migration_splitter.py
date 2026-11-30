"""Migration statement splitting uses sqlite3.complete_statement(), so
triggers and semicolons inside literals/identifiers/comments are safe."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from mena_medical.db.connection import MEMORY, open_database
from mena_medical.db.migrations import MIGRATIONS_DIR, current_version, migrate, split_statements
from mena_medical.errors import SchemaVersionError

TRICKY = """
-- comment with ; semicolon
/* block comment ; with ; semicolons */
CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT NOT NULL DEFAULT 'a;b', "odd;name" TEXT);
INSERT INTO notes(body) VALUES ('one; two; three');
INSERT INTO notes(body) VALUES ('it''s; quoted');
CREATE TABLE log(msg TEXT);
CREATE TRIGGER trg_notes AFTER INSERT ON notes
BEGIN
    INSERT INTO log(msg) VALUES ('inserted; ' || NEW.body);
    UPDATE notes SET "odd;name" = 'x;y' WHERE id = NEW.id;
END;
CREATE TRIGGER trg_block BEFORE DELETE ON notes
WHEN OLD.body = 'keep;me'
BEGIN
    SELECT RAISE(ABORT, 'cannot delete; publish a new one');
END;
INSERT INTO notes(body) VALUES ('keep;me');
-- trailing comment ;
"""


class SplitterTests(unittest.TestCase):
    def test_statement_boundaries(self):
        stmts = split_statements(TRICKY)
        self.assertEqual(len(stmts), 7)
        self.assertTrue(stmts[4].lstrip().startswith("CREATE TRIGGER trg_notes"))
        self.assertTrue(stmts[4].rstrip().endswith("END;"))
        self.assertIn("'cannot delete; publish a new one'", stmts[5])
        for s in stmts:
            self.assertTrue(sqlite3.complete_statement(s), s)

    def test_naive_split_would_have_broken_this(self):
        self.assertGreater(len([s for s in TRICKY.split(";") if s.strip()]), 7)

    def test_executes_in_one_transaction(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0001_tricky.sql").write_text(TRICKY, encoding="utf-8")
            conn = open_database(MEMORY)
            self.assertEqual(migrate(conn, Path(d)), [1])
            bodies = [r[0] for r in conn.execute("SELECT body FROM notes ORDER BY id")]
            self.assertEqual(bodies, ["one; two; three", "it's; quoted", "keep;me"])
            # the trigger exists only for the last insert
            self.assertEqual([r[0] for r in conn.execute("SELECT msg FROM log")], ["inserted; keep;me"])
            self.assertEqual(conn.execute('SELECT "odd;name" FROM notes WHERE id = 3').fetchone()[0], "x;y")
            with self.assertRaises(sqlite3.IntegrityError) as ctx:
                conn.execute("DELETE FROM notes WHERE body = 'keep;me'")
            self.assertIn("publish a new one", str(ctx.exception))

    def test_failure_inside_trigger_file_rolls_back_everything(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0001_bad.sql").write_text(TRICKY + "\nCREATE TABLE notes(x);", encoding="utf-8")
            conn = open_database(MEMORY)
            with self.assertRaises(sqlite3.Error):
                migrate(conn, Path(d))
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
            self.assertFalse({"notes", "log", "trg_notes"} & names)
            self.assertEqual(current_version(conn), 0)

    def test_incomplete_trailing_statement_rejected(self):
        for sql in ("CREATE TABLE a(x);\nCREATE TABLE b(y)", "CREATE TRIGGER t AFTER INSERT ON a BEGIN SELECT 1;",
                    "INSERT INTO a VALUES ('unterminated;"):
            with self.assertRaises(SchemaVersionError, msg=sql):
                split_statements(sql)

    def test_comment_only_and_empty(self):
        self.assertEqual(split_statements(""), [])
        self.assertEqual(split_statements("-- nothing ;\n/* ; */\n"), [])

    def test_shipped_migrations_split_cleanly(self):
        for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
            stmts = split_statements(f.read_text(encoding="utf-8"))
            self.assertTrue(stmts, f.name)
        v3 = split_statements((MIGRATIONS_DIR / "0003_withdrawal_safeguards.sql").read_text(encoding="utf-8"))
        self.assertEqual(sum(s.lstrip().startswith("CREATE TRIGGER") for s in v3), 2)


if __name__ == "__main__":
    unittest.main()
