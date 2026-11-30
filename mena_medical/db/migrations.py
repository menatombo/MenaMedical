"""Versioned schema migrations.

Migrations are plain ``NNNN_name.sql`` files shipped in ``db/migrations/``.
Each is applied in its own transaction and recorded in ``schema_migrations``.
The database ``PRAGMA user_version`` mirrors the highest applied version.
A database whose version is newer than this build knows is refused rather than
modified.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from ..errors import SchemaVersionError

_MIGRATION_NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path

    def sql(self) -> str:
        return self.path.read_text(encoding="utf-8")


def discover_migrations(directory: Optional[Path] = None) -> List[Migration]:
    directory = Path(directory or MIGRATIONS_DIR)
    if not directory.is_dir():
        raise SchemaVersionError("Schema migration files are missing from the application folder.")
    found = []
    for entry in sorted(directory.iterdir()):
        m = _MIGRATION_NAME.match(entry.name)
        if m:
            found.append(Migration(int(m.group(1)), m.group(2), entry))
    versions = [m.version for m in found]
    if not found or versions != list(range(1, len(found) + 1)):
        raise SchemaVersionError("Schema migrations are not a contiguous sequence starting at 1.")
    return found


def latest_version(directory: Optional[Path] = None) -> int:
    return discover_migrations(directory)[-1].version


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )


def current_version(conn: sqlite3.Connection) -> int:
    _ensure_migrations_table(conn)
    row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
    table_version = int(row[0])
    pragma_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if pragma_version != table_version:
        raise SchemaVersionError("Schema version markers disagree; the database may be damaged.")
    return table_version


def migrate(conn: sqlite3.Connection, directory: Optional[Path] = None) -> List[int]:
    """Apply pending migrations. Returns the list of versions applied."""
    migrations = discover_migrations(directory)
    known = migrations[-1].version
    have = current_version(conn)
    if have > known:
        raise SchemaVersionError(
            f"Database schema version {have} is newer than this build supports ({known})."
        )
    applied = []
    for migration in migrations:
        if migration.version <= have:
            continue
        sql = migration.sql()
        try:
            conn.execute("BEGIN")
            # executescript() would COMMIT implicitly and break the
            # one-transaction-per-migration guarantee, so statements are split
            # with sqlite3.complete_statement() and executed individually.
            for statement in split_statements(sql):
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, datetime.now(timezone.utc).isoformat()),
            )
            # PRAGMA does not accept bound parameters; the value is an int we control.
            conn.execute(f"PRAGMA user_version = {int(migration.version)}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        applied.append(migration.version)
    return applied


def split_statements(sql: str) -> List[str]:
    """Split SQL into complete statements using SQLite's own tokenizer
    (``sqlite3.complete_statement``). Handles semicolons inside string
    literals, quoted identifiers, comments and trigger bodies. Raises
    SchemaVersionError if trailing text is not a complete statement."""
    statements: List[str] = []
    buf: List[str] = []
    for ch in sql:
        buf.append(ch)
        if ch == ";":
            candidate = "".join(buf)
            if sqlite3.complete_statement(candidate):
                text = candidate.strip()
                if _has_code(text):
                    statements.append(text)
                buf = []
    rest = "".join(buf)
    if _has_code(rest):
        raise SchemaVersionError("A migration file ends with an incomplete SQL statement.")
    return statements


def _has_code(text: str) -> bool:
    """True if text contains anything other than whitespace and SQL comments."""
    i, n = 0, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j == -1 else j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
        else:
            return True
    return False
