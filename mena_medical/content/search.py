"""Lexical search: SQLite FTS5 when available, LIKE-based fallback otherwise.

User text is never interpolated into SQL. Queries are reduced to word tokens
(``\\w+``), which are then either bound as an FTS5 MATCH parameter (each token
quoted, so FTS5 operators in user text have no effect) or bound as escaped
LIKE patterns.
"""

from __future__ import annotations

import re
import sqlite3
from typing import List

MAX_QUERY_CHARS = 200
MAX_TOKENS = 8
_TOKEN = re.compile(r"\w+", re.UNICODE)


def detect_fts5(conn: sqlite3.Connection) -> bool:
    """True if this SQLite build can create FTS5 tables."""
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.__mena_fts5_probe USING fts5(x)")
        conn.execute("DROP TABLE temp.__mena_fts5_probe")
        return True
    except sqlite3.Error:
        return False


def tokenize(query: str) -> List[str]:
    if not isinstance(query, str):
        return []
    tokens = [t.lower() for t in _TOKEN.findall(query[:MAX_QUERY_CHARS])]
    unique: List[str] = []
    for t in tokens:
        if t not in unique:
            unique.append(t)
    return unique[:MAX_TOKENS]


def fts_match_expression(tokens: List[str]) -> str:
    # Tokens contain only word characters, so wrapping in double quotes is safe;
    # the trailing * enables prefix matching for partial words.
    return " AND ".join(f'"{t}"*' for t in tokens)


def like_patterns(tokens: List[str]) -> List[str]:
    out = []
    for t in tokens:
        escaped = t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        out.append(f"%{escaped}%")
    return out


def build_haystack(topic_title: str, aliases: str, title: str, body: str) -> str:
    return " ".join([topic_title, aliases.replace("|", " "), title, body]).lower()
