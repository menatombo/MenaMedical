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
from ..assessment.engine import (CONTENT_ACTIVE, CONTENT_MISSING, CONTENT_SUPERSEDED, CONTENT_WITHDRAWN,
                                 PathwayStatus)
from ..config import ContentGate
from ..errors import ContentGateError, KnowledgeStoreError, PathwayDefinitionError, PathwayUnavailableError
from .search import (build_haystack, detect_fts5, fts_match_expression, like_patterns, token_prefix_match,
                     tokenize)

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


# Reference-link resolution states (see resolve_finding_references).
REF_AVAILABLE = "available"
REF_MISSING = "missing"            # the linked reference_id has no entry in the active content class
REF_INCOMPATIBLE = "incompatible"  # an entry exists, but not for the linked protocol version / release
REF_WITHDRAWN = "withdrawn"        # the linked entry was withdrawn; its text is not shown
REF_UNLINKED = "unlinked"          # the pathway declares a reference id but no link row exists


@dataclass(frozen=True)
class ReferenceLink:
    """One finding-to-reference link, resolved offline from SQLite. Only
    ``status == REF_AVAILABLE`` carries title/body text; every other status
    carries an explicit ``message`` and no substitute text."""

    finding_kind: str
    finding_id: str
    reference_id: str
    expected_protocol_version: str
    status: str
    message: str = ""
    title: str = ""
    body: str = ""
    found_protocol_versions: Tuple[str, ...] = ()
    release_id: str = ""
    source_id: str = ""
    source_title: str = ""
    source_revision: str = ""
    is_synthetic: bool = True

    @property
    def available(self) -> bool:
        return self.status == REF_AVAILABLE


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
                             "record_id UNINDEXED, content_class UNINDEXED, haystack,"
                             " tokenize='unicode61 remove_diacritics 0')")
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
            if token_prefix_match(tokens, " ".join((t.title,) + t.aliases)):
                results.append(SearchResult("topic", t.topic_id, None, t.title, "Topic"))
        where, params = self._record_filter()
        if self.search_mode == SEARCH_MODE_FTS5:
            sql = (f"SELECT {self._RECORD_COLS} FROM reference_fts f"
                   " JOIN reference_records r ON r.record_id = f.record_id"
                   " JOIN topics t ON t.topic_id = r.topic_id"
                   f" WHERE reference_fts MATCH ? AND f.content_class = ? AND {where}"
                   " ORDER BY t.sort_order, r.sort_order, r.record_id LIMIT ?")
            args = (fts_match_expression(tokens), self.gate.content_class, *params, limit)
        else:
            likes = like_patterns(tokens)
            clause = " AND ".join("s.haystack LIKE ? ESCAPE '\\'" for _ in likes)
            sql = (f"SELECT {self._RECORD_COLS} FROM reference_search_text s"
                   " JOIN reference_records r ON r.record_id = s.record_id"
                   " JOIN topics t ON t.topic_id = r.topic_id"
                   f" WHERE {clause} AND s.content_class = ? AND {where}"
                   " ORDER BY t.sort_order, r.sort_order, r.record_id LIMIT ?")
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

    def list_current_pathways(self) -> List[Tuple[str, str, str]]:
        """Pathways that may start a new session: gate-filtered and ``active``
        (not withdrawn, part of the active release)."""
        return [p for p in self.list_pathways() if self.pathway_status(p[0], p[1]).state == CONTENT_ACTIVE]

    def _active_release_id(self) -> Optional[str]:
        if not self.gate.is_synthetic:
            return self.gate.clinical_release_id
        rows = self._conn.execute(
            "SELECT release_id FROM content_releases WHERE content_class = ? AND status <> 'withdrawn'"
            " ORDER BY created_at DESC, release_id DESC", ("synthetic",)).fetchall()
        return rows[0]["release_id"] if rows else None

    def pathway_status(self, pathway_id: str, version: str) -> PathwayStatus:
        """Rules (docs/CLINICAL_CONTENT_GOVERNANCE.md §5a):
        * missing    - no such version in the active content class;
        * withdrawn  - the version is withdrawn (whatever release it is in);
        * superseded - the version is not part of the active release; the
                       current version is the one in the active release, if any;
        * active     - not withdrawn and part of the active release."""
        if not isinstance(pathway_id, str) or not isinstance(version, str):
            return PathwayStatus(CONTENT_MISSING, None, "Unknown pathway.")
        row = self._conn.execute(
            "SELECT release_id, is_withdrawn, content_class FROM assessment_pathways"
            " WHERE pathway_id = ? AND version = ? AND content_class = ?",
            (pathway_id, version, self.gate.content_class)).fetchone()
        if row is None:
            return PathwayStatus(CONTENT_MISSING, None, "This assessment pathway is not available.")
        active_release = self._active_release_id()
        current = self._conn.execute(
            "SELECT version FROM assessment_pathways WHERE pathway_id = ? AND content_class = ?"
            " AND release_id = ? AND is_withdrawn = 0 AND version <> ?",
            (pathway_id, self.gate.content_class, active_release, version)).fetchone()
        current_version = current["version"] if current else None
        if row["is_withdrawn"]:
            return PathwayStatus(CONTENT_WITHDRAWN, current_version,
                                 "This pathway version has been withdrawn. Do not continue it."
                                 + (" Restart on the current version." if current_version else
                                    " Use the reference content and seek qualified help."))
        if row["release_id"] != active_release:
            return PathwayStatus(CONTENT_SUPERSEDED, current_version,
                                 "This pathway version has been replaced by a newer release."
                                 + (" Restart on the current version." if current_version else ""))
        return PathwayStatus(CONTENT_ACTIVE)

    def get_pathway(self, pathway_id: str, version: str, include_inactive: bool = False) -> Pathway:
        """Load and validate a pathway in the active content class. By default
        only non-withdrawn rows are returned; ``include_inactive`` lets the
        engine validate and safely display sessions on withdrawn or superseded
        versions (progression is still blocked via ``pathway_status``)."""
        if not isinstance(pathway_id, str) or not isinstance(version, str):
            raise PathwayUnavailableError("That assessment pathway is not available.")
        if include_inactive:
            where, params = "p.content_class = ? AND p.is_synthetic = ?", (
                self.gate.content_class, 1 if self.gate.is_synthetic else 0)
        else:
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

    def load_pathway_for_engine(self, pathway_id: str, version: str) -> Pathway:
        return self.get_pathway(pathway_id, version, include_inactive=True)

    def pathway_definition_sha256(self, pathway_id: str, version: str) -> Optional[str]:
        """Stored definition hash of one pathway version in the active gate (or
        None). Used by the session store to refuse reinterpreting a saved session
        against different protocol content."""
        try:
            row = self._conn.execute(
                "SELECT definition_sha256 FROM assessment_pathways WHERE pathway_id = ? AND version = ?"
                " AND content_class = ?", (pathway_id, version, self.gate.content_class)).fetchone()
        except sqlite3.Error as exc:
            raise KnowledgeStoreError("The pathway could not be read.") from exc
        return row["definition_sha256"] if row is not None else None

    # -- reference navigation ----------------------------------------------------
    def resolve_finding_references(self, pathway_id: str, version: str, finding_kind: str, finding_id: str,
                                   declared_ids: Tuple[str, ...] = ()) -> List[ReferenceLink]:
        """Resolve the reference entries linked to one assessment finding, by
        stable ids, within the active content gate. ``declared_ids`` are the
        reference ids the pathway definition itself declares (terminal
        ``protocol_ids``); any without a link row is reported as unlinked.
        Never raises for missing data: problems are returned as explicit
        statuses. Raises KnowledgeStoreError only if the database fails."""
        if finding_kind not in ("terminal", "escalation"):
            raise KnowledgeStoreError("Unknown finding kind.")
        try:
            prow = self._conn.execute(
                "SELECT release_id FROM assessment_pathways WHERE pathway_id = ? AND version = ?"
                " AND content_class = ?", (pathway_id, version, self.gate.content_class)).fetchone()
            rows = self._conn.execute(
                "SELECT reference_id, protocol_version FROM assessment_reference_links WHERE pathway_id = ?"
                " AND version = ? AND finding_kind = ? AND finding_id = ? ORDER BY sort_order, reference_id",
                (pathway_id, version, finding_kind, finding_id)).fetchall()
            out: List[ReferenceLink] = []
            for row in rows:
                out.append(self._resolve_one(finding_kind, finding_id, row["reference_id"], row["protocol_version"],
                                             prow["release_id"] if prow is not None else None))
        except sqlite3.Error as exc:
            raise KnowledgeStoreError("Reference links could not be read.") from exc
        linked = {r.reference_id for r in out}
        for rid in declared_ids:
            if rid not in linked:
                out.append(ReferenceLink(finding_kind, finding_id, rid, "", REF_UNLINKED,
                                         "This finding names a reference entry, but no reference link is "
                                         "recorded for it in this content release."))
        return out

    def _resolve_one(self, kind: str, finding_id: str, reference_id: str, protocol_version: str,
                     pathway_release: Optional[str]) -> ReferenceLink:
        where = "p.content_class = ? AND p.is_synthetic = ?"
        params: tuple = (self.gate.content_class, 1 if self.gate.is_synthetic else 0)
        if not self.gate.is_synthetic:
            where += " AND p.review_status IN ('approved', 'withdrawn') AND p.release_id = ?"
            params += (self.gate.clinical_release_id,)
        rows = self._conn.execute(
            "SELECT p.*, s.title AS source_title FROM protocol_references p LEFT JOIN sources s"
            f" ON s.source_id = p.source_id WHERE p.reference_id = ? AND {where} ORDER BY p.protocol_version",
            (reference_id, *params)).fetchall()
        base = dict(finding_kind=kind, finding_id=finding_id, reference_id=reference_id,
                    expected_protocol_version=protocol_version)
        if not rows:
            return ReferenceLink(**base, status=REF_MISSING,
                                 message="Reference entry not found in the local content. No substitute text is "
                                         "shown.")
        versions = tuple(r["protocol_version"] for r in rows)
        match = next((r for r in rows if r["protocol_version"] == protocol_version), None)
        if match is None:
            return ReferenceLink(**base, status=REF_INCOMPATIBLE, found_protocol_versions=versions,
                                 message=f"Incompatible reference: this finding expects protocol version "
                                         f"{protocol_version}, but only {', '.join(versions)} is available locally.")
        self._check_row(match["content_class"])
        meta = dict(found_protocol_versions=versions, release_id=match["release_id"],
                    source_id=match["source_id"] or "", source_title=match["source_title"] or "",
                    source_revision=match["source_revision"] or "", is_synthetic=bool(match["is_synthetic"]))
        if match["is_withdrawn"]:
            return ReferenceLink(**base, status=REF_WITHDRAWN, **meta,
                                 message="This reference entry has been withdrawn and is not shown.")
        if pathway_release is not None and match["release_id"] != pathway_release:
            return ReferenceLink(**base, status=REF_INCOMPATIBLE, **meta,
                                 message="Incompatible reference: the entry belongs to a different content "
                                         "release than this pathway version.")
        return ReferenceLink(**base, status=REF_AVAILABLE, title=match["title"], body=match["body"], **meta)
