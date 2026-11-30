"""Opening and checking SQLite databases."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Union

from ..errors import KnowledgeStoreError

MEMORY = ":memory:"


def open_database(path: Union[str, Path], create: bool = True) -> sqlite3.Connection:
    """Open a database in autocommit mode (transactions are explicit).

    Raises KnowledgeStoreError if the file is missing (and ``create`` is False),
    unreadable, not a database, or fails ``PRAGMA quick_check``."""
    target = str(path)
    if target != MEMORY:
        p = Path(path)
        if not create and not p.is_file():
            raise KnowledgeStoreError("The local knowledge database was not found.")
        if create:
            p.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = sqlite3.connect(target, isolation_level=None)
    except sqlite3.Error as exc:
        raise KnowledgeStoreError("The local knowledge database could not be opened.") from exc
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        result = conn.execute("PRAGMA quick_check").fetchone()
        if result is None or result[0] != "ok":
            raise KnowledgeStoreError("The local knowledge database failed its integrity check.")
    except sqlite3.DatabaseError as exc:
        conn.close()
        raise KnowledgeStoreError("The local knowledge database is damaged or is not a database.") from exc
    except KnowledgeStoreError:
        conn.close()
        raise
    return conn


def foreign_key_violations(conn: sqlite3.Connection) -> int:
    return len(conn.execute("PRAGMA foreign_key_check").fetchall())
