"""Import of synthetic development fixtures.

Every fixture file must declare itself synthetic, every record body must begin
with SYNTHETIC_MARKER, and unknown fields are rejected. Fixtures can only ever
be stored with ``content_class = 'synthetic'`` and review status ``draft``; the
schema forbids synthetic rows from being marked approved.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..assessment.definition import parse_pathway
from ..errors import FixtureError, PathwayDefinitionError

SYNTHETIC_MARKER = "SYNTHETIC TEST FIXTURE \u2014 NOT MEDICAL GUIDANCE"
SYNTHETIC_TITLE_PREFIX = "[SYNTHETIC]"
FIXTURE_FORMAT = 1
MAX_FIXTURE_BYTES = 2 * 1024 * 1024

_REF_TOP = {"fixture_format", "fixture_set", "content_class", "is_synthetic", "notice",
            "release", "source", "categories", "topics", "records"}
_RELEASE = {"release_id", "label", "content_version"}
_SOURCE = {"source_id", "title", "notes"}
_CATEGORY = {"category_id", "title", "sort_order"}
_TOPIC = {"topic_id", "category_id", "title", "aliases", "sort_order", "is_life_threatening_access"}
_RECORD = {"record_id", "topic_id", "title", "body", "sort_order"}
_PATH_TOP = {"fixture_format", "fixture_set", "content_class", "is_synthetic", "notice",
             "release_id", "pathways"}
_LINK_TOP = {"fixture_format", "fixture_set", "content_class", "is_synthetic", "notice",
             "release_id", "protocol_references", "links", "coverage_exceptions"}
_PROTOCOL_REF = {"reference_id", "protocol_version", "title", "body", "source_revision"}
_LINK = {"pathway_id", "version", "finding_kind", "finding_id", "reference_id", "protocol_version", "sort_order"}
FINDING_KINDS = ("terminal", "escalation")
_EXCEPTION = {"pathway_id", "version", "finding_kind", "finding_id", "reason"}
# Only administrative end points may be exempt from reference coverage. Escalations
# and critical end points are always substantive and can never be exempt.
COVERAGE_EXCEPTION_REASONS = ("cancellation", "withdrawal", "technical_failure")
_REFERENCE_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
_PROTOCOL_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]{0,63}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read(path: Path) -> tuple[Dict[str, Any], str]:
    path = Path(path)
    if not path.is_file():
        raise FixtureError(f"Fixture file not found: {path.name}")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise FixtureError(f"Fixture file could not be read: {path.name}") from exc
    if len(raw) > MAX_FIXTURE_BYTES:
        raise FixtureError(f"Fixture file is too large: {path.name}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FixtureError(f"Fixture file is not valid UTF-8 JSON: {path.name}") from exc
    if not isinstance(data, dict):
        raise FixtureError(f"Fixture file must contain a JSON object: {path.name}")
    return data, hashlib.sha256(raw).hexdigest()


def _check_keys(obj: Any, allowed: set, required: Iterable[str], where: str) -> None:
    if not isinstance(obj, dict):
        raise FixtureError(f"{where} must be a JSON object.")
    unknown = set(obj) - allowed
    if unknown:
        raise FixtureError(f"{where} has unknown fields: {sorted(unknown)}")
    missing = [k for k in required if k not in obj]
    if missing:
        raise FixtureError(f"{where} is missing fields: {missing}")


def _check_synthetic_header(data: Dict[str, Any], where: str) -> None:
    if data.get("fixture_format") != FIXTURE_FORMAT:
        raise FixtureError(f"{where}: unsupported fixture_format.")
    if data.get("content_class") != "synthetic" or data.get("is_synthetic") is not True:
        raise FixtureError(f"{where}: fixtures must declare content_class 'synthetic' and is_synthetic true.")
    notice = data.get("notice")
    if not isinstance(notice, str) or SYNTHETIC_MARKER not in notice:
        raise FixtureError(f"{where}: notice must contain the synthetic marker.")


def _nonempty_str(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FixtureError(f"{where} must be a non-empty string.")
    return value


def _int(value: Any, where: str) -> int:
    if type(value) is not int:
        raise FixtureError(f"{where} must be an integer.")
    return value


def validate_reference_fixtures(data: Dict[str, Any]) -> Dict[str, Any]:
    _check_keys(data, _REF_TOP, _REF_TOP, "Reference fixture file")
    _check_synthetic_header(data, "Reference fixture file")
    _check_keys(data["release"], _RELEASE, _RELEASE, "release")
    _check_keys(data["source"], _SOURCE, ("source_id", "title"), "source")
    for key in _RELEASE:
        _nonempty_str(data["release"][key], f"release.{key}")
    _nonempty_str(data["source"]["source_id"], "source.source_id")
    _nonempty_str(data["source"]["title"], "source.title")
    categories = data["categories"]
    topics = data["topics"]
    records = data["records"]
    for name, value in (("categories", categories), ("topics", topics), ("records", records)):
        if not isinstance(value, list) or not value:
            raise FixtureError(f"{name} must be a non-empty list.")
    cat_ids = set()
    for i, c in enumerate(categories):
        _check_keys(c, _CATEGORY, _CATEGORY, f"categories[{i}]")
        cat_ids.add(_nonempty_str(c["category_id"], f"categories[{i}].category_id"))
        _nonempty_str(c["title"], f"categories[{i}].title")
        _int(c["sort_order"], f"categories[{i}].sort_order")
    topic_ids = set()
    for i, t in enumerate(topics):
        _check_keys(t, _TOPIC, _TOPIC, f"topics[{i}]")
        tid = _nonempty_str(t["topic_id"], f"topics[{i}].topic_id")
        if tid in topic_ids:
            raise FixtureError(f"Duplicate topic_id {tid}.")
        _nonempty_str(t["title"], f"topics[{i}].title")
        _int(t["sort_order"], f"topics[{i}].sort_order")
        if not isinstance(t["category_id"], str) or t["category_id"] not in cat_ids:
            raise FixtureError(f"topics[{i}] references unknown category.")
        if not isinstance(t["aliases"], list) or not all(isinstance(a, str) for a in t["aliases"]):
            raise FixtureError(f"topics[{i}].aliases must be a list of strings.")
        if not isinstance(t["is_life_threatening_access"], bool):
            raise FixtureError(f"topics[{i}].is_life_threatening_access must be a boolean.")
        topic_ids.add(tid)
    record_ids = set()
    for i, r in enumerate(records):
        _check_keys(r, _RECORD, _RECORD, f"records[{i}]")
        rid = _nonempty_str(r["record_id"], f"records[{i}].record_id")
        if rid in record_ids:
            raise FixtureError(f"Duplicate record_id {rid}.")
        _int(r["sort_order"], f"records[{i}].sort_order")
        if not isinstance(r["topic_id"], str) or r["topic_id"] not in topic_ids:
            raise FixtureError(f"records[{i}] references unknown topic.")
        title = _nonempty_str(r["title"], f"records[{i}].title")
        body = _nonempty_str(r["body"], f"records[{i}].body")
        if not title.startswith(SYNTHETIC_TITLE_PREFIX):
            raise FixtureError(f"records[{i}].title must start with {SYNTHETIC_TITLE_PREFIX}.")
        if not body.startswith(SYNTHETIC_MARKER):
            raise FixtureError(f"records[{i}].body must start with the synthetic marker.")
        record_ids.add(rid)
    return data


def validate_pathway_fixtures(data: Dict[str, Any]) -> List[Any]:
    _check_keys(data, _PATH_TOP, _PATH_TOP, "Pathway fixture file")
    _check_synthetic_header(data, "Pathway fixture file")
    pathways = data["pathways"]
    if not isinstance(pathways, list) or not pathways:
        raise FixtureError("pathways must be a non-empty list.")
    parsed = []
    for i, definition in enumerate(pathways):
        try:
            p = parse_pathway(definition)
        except PathwayDefinitionError as exc:
            raise FixtureError(f"pathways[{i}] is invalid: {exc}") from exc
        if not p.is_synthetic or not p.title.startswith(SYNTHETIC_TITLE_PREFIX):
            raise FixtureError(f"pathways[{i}] must be synthetic and titled {SYNTHETIC_TITLE_PREFIX}.")
        parsed.append((p, definition))
    return parsed


def validate_link_fixtures(data: Dict[str, Any], parsed_pathways: List[Any]) -> Dict[str, Any]:
    """Validate a knowledge package's reference entries, finding links and
    coverage. Fails closed (``FixtureError``) unless:

    * every reference_id and protocol_version is well formed and unique;
    * every link points at an existing finding of a loaded pathway version and
      at an existing reference entry with the *exact* protocol_version
      (an unknown id or an incompatible version is rejected);
    * every terminal ``protocol_ids`` entry is covered by a link;
    * every escalation and every substantive end point has at least one link,
      except administrative end points listed in ``coverage_exceptions``
      (reason: cancellation, withdrawal or technical failure). Escalations and
      critical end points can never be exempt.

    Missing references at runtime (drift after a validated load) are still
    reported explicitly and never remove an escalation."""
    _check_keys(data, _LINK_TOP, _LINK_TOP, "Reference link fixture file")
    _check_synthetic_header(data, "Reference link fixture file")
    refs, links, exceptions = data["protocol_references"], data["links"], data["coverage_exceptions"]
    if not isinstance(refs, list) or not isinstance(links, list) or not isinstance(exceptions, list):
        raise FixtureError("protocol_references, links and coverage_exceptions must be lists.")
    seen = set()
    ref_ids = set()
    for i, r in enumerate(refs):
        _check_keys(r, _PROTOCOL_REF, _PROTOCOL_REF, f"protocol_references[{i}]")
        key = (_nonempty_str(r["reference_id"], f"protocol_references[{i}].reference_id"),
               _nonempty_str(r["protocol_version"], f"protocol_references[{i}].protocol_version"))
        if not _REFERENCE_ID.match(key[0]) or len(key[0]) > 120:
            raise FixtureError(f"protocol_references[{i}].reference_id is malformed.")
        if not _PROTOCOL_VERSION.match(key[1]):
            raise FixtureError(f"protocol_references[{i}].protocol_version is malformed.")
        if key in seen:
            raise FixtureError(f"Duplicate protocol reference {key[0]} {key[1]}.")
        seen.add(key)
        ref_ids.add(key[0])
        _nonempty_str(r["source_revision"], f"protocol_references[{i}].source_revision")
        if not _nonempty_str(r["title"], f"protocol_references[{i}].title").startswith(SYNTHETIC_TITLE_PREFIX):
            raise FixtureError(f"protocol_references[{i}].title must start with {SYNTHETIC_TITLE_PREFIX}.")
        if not _nonempty_str(r["body"], f"protocol_references[{i}].body").startswith(SYNTHETIC_MARKER):
            raise FixtureError(f"protocol_references[{i}].body must start with the synthetic marker.")
    by_key = {(p.pathway_id, p.version): p for p, _ in parsed_pathways}
    link_keys = set()
    covered = set()
    for i, ln in enumerate(links):
        _check_keys(ln, _LINK, _LINK, f"links[{i}]")
        for k in _LINK - {"sort_order"}:
            _nonempty_str(ln[k], f"links[{i}].{k}")
        _int(ln["sort_order"], f"links[{i}].sort_order")
        p = by_key.get((ln["pathway_id"], ln["version"]))
        if p is None:
            raise FixtureError(f"links[{i}] refers to an unknown pathway version.")
        if ln["finding_kind"] not in FINDING_KINDS:
            raise FixtureError(f"links[{i}].finding_kind is invalid.")
        if ln["finding_kind"] == "terminal":
            node = p.nodes.get(ln["finding_id"])
            if node is None or not node.is_terminal:
                raise FixtureError(f"links[{i}] refers to an unknown terminal node.")
        elif ln["finding_id"] not in {e.escalation_id for e in p.escalations}:
            raise FixtureError(f"links[{i}] refers to an unknown escalation.")
        if not _REFERENCE_ID.match(ln["reference_id"]):
            raise FixtureError(f"links[{i}].reference_id is malformed.")
        if (ln["reference_id"], ln["protocol_version"]) not in seen:
            if ln["reference_id"] in ref_ids:
                raise FixtureError(f"links[{i}] names an incompatible protocol version of {ln['reference_id']}.")
            raise FixtureError(f"links[{i}] names an unknown reference {ln['reference_id']}.")
        key = (ln["pathway_id"], ln["version"], ln["finding_kind"], ln["finding_id"], ln["reference_id"])
        if key in link_keys:
            raise FixtureError(f"links[{i}] is a duplicate.")
        link_keys.add(key)
        covered.add(key[:4])
    exempt = set()
    for i, ex in enumerate(exceptions):
        _check_keys(ex, _EXCEPTION, _EXCEPTION, f"coverage_exceptions[{i}]")
        p = by_key.get((ex["pathway_id"], ex["version"]))
        if p is None:
            raise FixtureError(f"coverage_exceptions[{i}] refers to an unknown pathway version.")
        if ex["finding_kind"] != "terminal":
            raise FixtureError(f"coverage_exceptions[{i}]: escalations always need a reference.")
        node = p.nodes.get(ex["finding_id"]) if isinstance(ex["finding_id"], str) else None
        if node is None or not node.is_terminal:
            raise FixtureError(f"coverage_exceptions[{i}] refers to an unknown end point.")
        if node.critical or node.protocol_ids:
            raise FixtureError(f"coverage_exceptions[{i}]: a critical or protocol-bearing end point is substantive.")
        if ex["reason"] not in COVERAGE_EXCEPTION_REASONS:
            raise FixtureError(f"coverage_exceptions[{i}].reason must be one of {COVERAGE_EXCEPTION_REASONS}.")
        key = (ex["pathway_id"], ex["version"], "terminal", ex["finding_id"])
        if key in exempt or key in covered:
            raise FixtureError(f"coverage_exceptions[{i}] is a duplicate or the end point already has links.")
        exempt.add(key)
    for p, _ in parsed_pathways:
        for node in p.nodes.values():
            for rid in node.protocol_ids:
                if (p.pathway_id, p.version, "terminal", node.node_id, rid) not in link_keys:
                    raise FixtureError(f"Terminal {node.node_id} of {p.pathway_id} declares {rid} without a link.")
            key = (p.pathway_id, p.version, "terminal", node.node_id)
            if node.is_terminal and key not in covered and key not in exempt:
                raise FixtureError(f"End point {node.node_id} of {p.pathway_id} has no reference coverage.")
        for e in p.escalations:
            if (p.pathway_id, p.version, "escalation", e.escalation_id) not in covered:
                raise FixtureError(f"Escalation {e.escalation_id} of {p.pathway_id} has no reference coverage.")
    return data


def _delete_synthetic(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM assessment_reference_links WHERE pathway_id IN "
                 "(SELECT pathway_id FROM assessment_pathways WHERE content_class = ?)", ("synthetic",))
    conn.execute("DELETE FROM protocol_references WHERE content_class = ?", ("synthetic",))
    conn.execute("DELETE FROM reference_search_text WHERE content_class = ?", ("synthetic",))
    conn.execute(
        "DELETE FROM content_revisions WHERE record_id IN "
        "(SELECT record_id FROM reference_records WHERE content_class = ?)", ("synthetic",))
    conn.execute("DELETE FROM reference_records WHERE content_class = ?", ("synthetic",))
    synthetic_pathways = "(SELECT pathway_id FROM assessment_pathways WHERE content_class = ?)"
    for table in ("assessment_escalations", "assessment_transitions", "assessment_options", "assessment_nodes"):
        conn.execute(f"DELETE FROM {table} WHERE pathway_id IN {synthetic_pathways}", ("synthetic",))
    conn.execute(f"DELETE FROM pathway_withdrawals WHERE pathway_id IN {synthetic_pathways}", ("synthetic",))
    conn.execute("DELETE FROM assessment_pathways WHERE content_class = ?", ("synthetic",))
    conn.execute("DELETE FROM sources WHERE content_class = ?", ("synthetic",))
    conn.execute("DELETE FROM content_releases WHERE content_class = ?", ("synthetic",))


def load_synthetic_fixtures(conn: sqlite3.Connection, reference_file: Path, pathway_file: Path,
                            force: bool = False, links_file: Optional[Path] = None) -> bool:
    """Validate and import fixtures in one transaction. Returns True if data was
    (re)loaded, False if the stored fixtures already match the files.
    ``links_file`` adds reference entries and finding links and is validated
    for coverage; if it is given but missing or invalid nothing is loaded
    (fail closed). ``links_file=None`` (tests only) stores no links, and the
    UI then reports references as unavailable."""
    ref, ref_sha = _read(reference_file)
    paths, path_sha = _read(pathway_file)
    validate_reference_fixtures(ref)
    parsed_pathways = validate_pathway_fixtures(paths)
    if not isinstance(paths["release_id"], str) or paths["release_id"] != ref["release"]["release_id"]:
        raise FixtureError("Pathway fixtures must belong to the same synthetic release.")
    links, links_sha = None, ""
    if links_file is not None:
        if not Path(links_file).is_file():
            raise FixtureError("The reference link package is missing; content is not loaded (fail closed).")
        links, links_sha = _read(links_file)
        validate_link_fixtures(links, parsed_pathways)
        if links["release_id"] != ref["release"]["release_id"]:
            raise FixtureError("Reference link fixtures must belong to the same synthetic release.")
    digest = hashlib.sha256((ref_sha + path_sha).encode("ascii")).hexdigest()
    if links_sha:
        digest = hashlib.sha256((digest + links_sha).encode("ascii")).hexdigest()
    row = conn.execute("SELECT value FROM app_metadata WHERE key = ?", ("synthetic_fixture_sha256",)).fetchone()
    if row is not None and row[0] == digest and not force:
        return False

    now = _now()
    rel = ref["release"]
    src = ref["source"]
    conn.execute("BEGIN")
    try:
        _delete_synthetic(conn)
        conn.execute(
            "INSERT INTO content_releases(release_id, content_class, is_synthetic, label, content_version,"
            " status, created_at, notes) VALUES (?, 'synthetic', 1, ?, ?, 'draft', ?, ?)",
            (rel["release_id"], rel["label"], rel["content_version"], now, ref["notice"]))
        conn.execute(
            "INSERT INTO sources(source_id, content_class, is_synthetic, title, notes)"
            " VALUES (?, 'synthetic', 1, ?, ?)",
            (src["source_id"], src["title"], src.get("notes")))
        for c in ref["categories"]:
            conn.execute(
                "INSERT INTO categories(category_id, title, sort_order) VALUES (?, ?, ?)"
                " ON CONFLICT(category_id) DO UPDATE SET title = excluded.title, sort_order = excluded.sort_order",
                (c["category_id"], c["title"], int(c["sort_order"])))
        for t in ref["topics"]:
            conn.execute(
                "INSERT INTO topics(topic_id, category_id, title, aliases, sort_order, is_life_threatening_access)"
                " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(topic_id) DO UPDATE SET category_id = excluded.category_id,"
                " title = excluded.title, aliases = excluded.aliases, sort_order = excluded.sort_order,"
                " is_life_threatening_access = excluded.is_life_threatening_access",
                (t["topic_id"], t["category_id"], t["title"], "|".join(t["aliases"]), int(t["sort_order"]),
                 1 if t["is_life_threatening_access"] else 0))
        for r in ref["records"]:
            conn.execute(
                "INSERT INTO reference_records(record_id, topic_id, release_id, content_class, is_synthetic, title,"
                " body, source_id, current_revision, review_status, is_withdrawn, language, sort_order, created_at,"
                " updated_at) VALUES (?, ?, ?, 'synthetic', 1, ?, ?, ?, 1, 'draft', 0, 'en', ?, ?, ?)",
                (r["record_id"], r["topic_id"], rel["release_id"], r["title"], r["body"], src["source_id"],
                 int(r["sort_order"]), now, now))
            conn.execute(
                "INSERT INTO content_revisions(record_id, revision, title, body, source_id, change_note, created_at)"
                " VALUES (?, 1, ?, ?, ?, ?, ?)",
                (r["record_id"], r["title"], r["body"], src["source_id"], "Synthetic fixture import", now))
        for pathway, definition in parsed_pathways:
            _insert_pathway(conn, pathway, definition, rel["release_id"], now)
        if links is not None:
            for r in links["protocol_references"]:
                conn.execute(
                    "INSERT INTO protocol_references(reference_id, protocol_version, release_id, content_class,"
                    " is_synthetic, title, body, source_id, source_revision, review_status, is_withdrawn, created_at)"
                    " VALUES (?, ?, ?, 'synthetic', 1, ?, ?, ?, ?, 'draft', 0, ?)",
                    (r["reference_id"], r["protocol_version"], rel["release_id"], r["title"], r["body"],
                     src["source_id"], r["source_revision"], now))
            for ln in links["links"]:
                conn.execute(
                    "INSERT INTO assessment_reference_links(pathway_id, version, finding_kind, finding_id,"
                    " reference_id, protocol_version, sort_order) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (ln["pathway_id"], ln["version"], ln["finding_kind"], ln["finding_id"], ln["reference_id"],
                     ln["protocol_version"], ln["sort_order"]))
        conn.execute(
            "INSERT INTO app_metadata(key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            ("synthetic_fixture_sha256", digest))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return True


def _insert_pathway(conn, pathway, definition, release_id, now) -> None:
    canonical = json.dumps(definition, sort_keys=True, ensure_ascii=False)
    conn.execute(
        "INSERT INTO assessment_pathways(pathway_id, version, release_id, content_class, is_synthetic, title,"
        " start_node_id, review_status, is_withdrawn, definition_json, definition_sha256, created_at)"
        " VALUES (?, ?, ?, 'synthetic', 1, ?, ?, 'draft', 0, ?, ?, ?)",
        (pathway.pathway_id, pathway.version, release_id, pathway.title, pathway.start, canonical,
         hashlib.sha256(canonical.encode("utf-8")).hexdigest(), now))
    for node in pathway.nodes.values():
        conn.execute(
            "INSERT INTO assessment_nodes(pathway_id, version, node_id, node_type, prompt, answer_type,"
            " allow_unknown, is_critical) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (pathway.pathway_id, pathway.version, node.node_id, node.node_type, node.prompt, node.answer_type,
             1 if node.allow_unknown else 0, 1 if node.critical else 0))
        for i, opt in enumerate(node.options):
            conn.execute(
                "INSERT INTO assessment_options(pathway_id, version, node_id, option_value, label, sort_order)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (pathway.pathway_id, pathway.version, node.node_id, opt.value, opt.label, i))
    for tr in pathway.transitions:
        conn.execute(
            "INSERT INTO assessment_transitions(pathway_id, version, from_node_id, priority, predicate_json,"
            " to_node_id) VALUES (?, ?, ?, ?, ?, ?)",
            (pathway.pathway_id, pathway.version, tr.from_node, tr.priority,
             json.dumps(tr.when_raw, sort_keys=True), tr.to_node))
    for esc in pathway.escalations:
        conn.execute(
            "INSERT INTO assessment_escalations(pathway_id, version, escalation_id, priority, predicate_json,"
            " target_node_id, reason) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pathway.pathway_id, pathway.version, esc.escalation_id, esc.priority,
             json.dumps(esc.when_raw, sort_keys=True), esc.target, esc.reason))
