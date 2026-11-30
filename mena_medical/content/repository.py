"""ContentRepository: the only read path from the knowledge database to the UI
and engine. Every content query binds the active ContentGate's content class
(and, for clinical content, the pinned release, approved status and
non-withdrawn state), so synthetic fixtures and clinical content can never be
mixed in one result set."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Tuple

from ..assessment.definition import Pathway, parse_pathway
from ..config import ContentGate
from ..errors import ContentGateError, KnowledgeStoreError, PathwayDefinitionError, PathwayUnavailableError
from .search import build_haystack, detect_fts5, fts_match_expression, like_patterns, tokenize

SEARCH_MODE_FTS5 = "fts5"
SEARCH_MODE_FALLBACK = "basic"


@dataclass(frozen=True)
class Topic:
    topic_id: str
    category_id: str
    title: str
    aliases: Tuple[str, ...]
    sort_order: int
    life_threatening_access: bool


@dataclass(frozen=True)
class ReferenceRecord:
    record_id: str
    topic_id: str
    title: str
    body: str
    content_class: str
    is_synthetic: bool
    review_status: str
    revision: int
    release_id: str


@dataclass(frozen=True)
class SearchResult:
    kind: str  # "topic" or "record"
    topic_id: str
    record_id: Optional[str]
    title: str
    snippet: str


class ContentRepository:
    def __init__(self, conn: sqlite3.Connection, gate: ContentGate, use_fts: Optional[bool] = None):
        if not isinstance(gate, ContentGate):
            raise ContentGateError("A content gate is required.")
        self._conn = conn
        self.gate = gate
        available = detect_fts5(conn)
        self.fts_available = available
        self.search_mode = SEARCH_MODE_FTS5 if (available and use_fts is not False) else SEARCH_MODE_FALLBACK

    # -- gating ----------------------------------------------------------------
    def _record_filter(self, alias: str = "r") -> Tuple[str, tuple]:
        if self.gate.is_synthetic:
            return (f"{alias}.content_class = ? AND {alias}.is_synthetic = 1 AND {alias}.is_withdrawn = 0",
                    ("synthetic",))
        if not self.gate.clinical_release_id:
            raise ContentGateError("Clinical gate without a pinned release.")
        return (f"{alias}.content_class = ? AND {alias}.is_synthetic = 0 AND {alias}.review_status = ?"
                f" AND {alias}.is_withdrawn = 0 AND {alias}.release_id = ?",
                ("clinical", "approved", self.gate.clinical_release_id))

    def _check_row(self, content_class: str) -> None:
        # Defence in depth: never hand out a row from the wrong class.
        if content_class != self.gate.content_class:
            raise ContentGateError("Content outside the active gate was returned by the database.")

    # -- index -----------------------------------------------------------------
    def rebuild_search_index(self) -> None:
        conn = self._conn
        conn.execute("BEGIN")
        try:
            conn.execute("DELETE FROM reference_search_text")
            rows = conn.execute(
                "SELECT r.record_id, r.topic_id, r.content_class, r.title, r.body, t.title AS topic_title, t.aliases"
                " FROM reference_records r JOIN topics t ON t.topic_id = r.topic_id").fetchall()
            for row in rows:
                conn.execute(
                    "INSERT INTO reference_search_text(record_id, topic_id, content_class, haystack)"
                    " VALUES (?, ?, ?, ?)",
                    (row["record_id"], row["topic_id"], row["content_class"],
                     build_haystack(row["topic_title"], row["aliases"], row["title"], row["body"])))
            if self.fts_available:
                conn.execute("DROP TABLE IF EXISTS reference_fts")
                conn.execute("CREATE VIRTUAL TABLE reference_fts USING fts5("
                             "record_id UNINDEXED, content_class UNINDEXED, haystack, tokenize='unicode61')")
                conn.execute("INSERT INTO reference_fts(record_id, content_class, haystack)"
                             " SELECT record_id, content_class, haystack FROM reference_search_text")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    # -- topics and records ------------------------------------------------------
    def list_topics(self) -> List[Topic]:
        rows = self._conn.execute(
            "SELECT topic_id, category_id, title, aliases, sort_order, is_life_threatening_access"
            " FROM topics ORDER BY sort_order, title").fetchall()
        return [Topic(r["topic_id"], r["category_id"], r["title"],
                      tuple(a for a in r["aliases"].split("|") if a), r["sort_order"],
                      bool(r["is_life_threatening_access"])) for r in rows]

    def get_topic(self, topic_id: str) -> Optional[Topic]:
        for t in self.list_topics():
            if t.topic_id == topic_id:
                return t
        return None

    def _to_record(self, r) -> ReferenceRecord:
        self._check_row(r["content_class"])
        return ReferenceRecord(r["record_id"], r["topic_id"], r["title"], r["body"], r["content_class"],
                               bool(r["is_synthetic"]), r["review_status"], r["current_revision"], r["release_id"])

    _RECORD_COLS = ("r.record_id, r.topic_id, r.title, r.body, r.content_class, r.is_synthetic,"
                    " r.review_status, r.current_revision, r.release_id")

    def get_reference_records(self, topic_id: str) -> List[ReferenceRecord]:
        where, params = self._record_filter()
        rows = self._conn.execute(
            f"SELECT {self._RECORD_COLS} FROM reference_records r WHERE r.topic_id = ? AND {where}"
            " ORDER BY r.sort_order, r.record_id", (topic_id, *params)).fetchall()
        return [self._to_record(r) for r in rows]

    def get_record(self, record_id: str) -> Optional[ReferenceRecord]:
        where, params = self._record_filter()
        r = self._conn.execute(
            f"SELECT {self._RECORD_COLS} FROM reference_records r WHERE r.record_id = ? AND {where}",
            (record_id, *params)).fetchone()
        return self._to_record(r) if r else None

    # -- search ----------------------------------------------------------------
    def search(self, query: str, limit: int = 20) -> List[SearchResult]:
        tokens = tokenize(query)
        limit = max(1, min(int(limit), 100))
        if not tokens:
            return []
        results: List[SearchResult] = []
        for t in self.list_topics():
            hay = " ".join((t.title,) + t.aliases).lower()
            if all(tok in hay for tok in tokens):
                results.append(SearchResult("topic", t.topic_id, None, t.title, "Topic"))
        where, params = self._record_filter()
        if self.search_mode == SEARCH_MODE_FTS5:
            sql = (f"SELECT {self._RECORD_COLS} FROM reference_fts f"
                   " JOIN reference_records r ON r.record_id = f.record_id"
                   f" WHERE reference_fts MATCH ? AND f.content_class = ? AND {where}"
                   " ORDER BY bm25(reference_fts), r.sort_order LIMIT ?")
            args = (fts_match_expression(tokens), self.gate.content_class, *params, limit)
        else:
            likes = like_patterns(tokens)
            clause = " AND ".join("s.haystack LIKE ? ESCAPE '\\'" for _ in likes)
            sql = (f"SELECT {self._RECORD_COLS} FROM reference_search_text s"
                   " JOIN reference_records r ON r.record_id = s.record_id"
                   " JOIN topics t ON t.topic_id = r.topic_id"
                   f" WHERE {clause} AND s.content_class = ? AND {where}"
                   " ORDER BY t.sort_order, r.sort_order LIMIT ?")
            args = (*likes, self.gate.content_class, *params, limit)
        try:
            rows = self._conn.execute(sql, args).fetchall()
        except sqlite3.Error as exc:
            raise KnowledgeStoreError("Search is temporarily unavailable.") from exc
        for r in rows:
            rec = self._to_record(r)
            snippet = rec.body if len(rec.body) <= 160 else rec.body[:157] + "..."
            results.append(SearchResult("record", rec.topic_id, rec.record_id, rec.title, snippet))
        return results[:limit]

    # -- pathways ----------------------------------------------------------------
    def list_pathways(self) -> List[Tuple[str, str, str]]:
        where, params = self._record_filter("p")
        rows = self._conn.execute(
            f"SELECT p.pathway_id, p.version, p.title FROM assessment_pathways p WHERE {where}"
            " ORDER BY p.pathway_id, p.version", params).fetchall()
        return [(r["pathway_id"], r["version"], r["title"]) for r in rows]

    def get_pathway(self, pathway_id: str, version: str) -> Pathway:
        where, params = self._record_filter("p")
        row = self._conn.execute(
            f"SELECT p.definition_json, p.content_class FROM assessment_pathways p"
            f" WHERE p.pathway_id = ? AND p.version = ? AND {where}", (pathway_id, version, *params)).fetchone()
        if row is None:
            raise PathwayUnavailableError("That assessment pathway is not available.")
        self._check_row(row["content_class"])
        try:
            definition = json.loads(row["definition_json"])
        except ValueError as exc:
            raise PathwayDefinitionError("Stored pathway definition is malformed.") from exc
        pathway = parse_pathway(definition)
        if pathway.content_class != self.gate.content_class:
            raise ContentGateError("Pathway content class does not match the active gate.")
        return pathway
