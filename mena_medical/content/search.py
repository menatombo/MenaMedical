"""Lexical search: SQLite FTS5 when available, LIKE-based fallback otherwise.

Both paths have the same matching semantics (verified by parity tests):

* Normalisation: text is split into tokens of Unicode letters and digits
  (``[^\\W_]+``: underscore and punctuation separate tokens) and lowercased
  with ``str.lower``. Diacritics are kept (``café`` does not match ``cafe``).
* The index stores the normalised token string, so FTS5 (``unicode61``,
  ``remove_diacritics 0``) and the fallback see identical tokens.
* Matching: every query token must be a *prefix of some token* in the entry
  (``"tok"*`` in FTS5; ``LIKE '% tok%'`` against ``' tok1 tok2 '`` in the
  fallback). Mid-word substrings do not match in either path.
* Ordering: topic order, then record order (no relevance ranking), so both
  paths return identical lists.

User text is never interpolated into SQL: tokens are bound as a MATCH
parameter (each quoted, so FTS5 operators in user text have no effect) or as
escaped LIKE patterns.
"""

from __future__ import annotations

import re
import sqlite3
from typing import List

MAX_QUERY_CHARS = 200
MAX_TOKENS = 8
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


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
    """Token-prefix patterns for the normalised haystack ``' tok1 tok2 '``."""
    out = []
    for t in tokens:
        escaped = t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        out.append(f"% {escaped}%")
    return out


def normalise(text: str) -> List[str]:
    """All tokens of a text, normalised exactly like query tokens (no limits)."""
    return [t.lower() for t in _TOKEN.findall(text or "")]


def build_haystack(topic_title: str, aliases: str, title: str, body: str) -> str:
    tokens = normalise(" ".join([topic_title, aliases.replace("|", " "), title, body]))
    return " " + " ".join(tokens) + " "


def token_prefix_match(query_tokens: List[str], text: str) -> bool:
    """Python implementation of the same rule (used for topic titles/aliases)."""
    tokens = normalise(text)
    return all(any(tok.startswith(q) for tok in tokens) for q in query_tokens)
