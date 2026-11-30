"""Content administration operations (withdrawal). Used by tests today and by
future release tooling. These never run from the UI.

After any call here, callers must invalidate cached pathways
(``AssessmentEngine.invalidate``); the engine also re-checks status on every
operation, so a missed invalidation cannot let a withdrawn version progress.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from ..errors import KnowledgeStoreError


def withdraw_pathway(conn: sqlite3.Connection, pathway_id: str, version: str, reason: str, actor: str) -> None:
    """Withdraw one pathway version. Irreversible: a schema trigger forbids
    reinstating it; publish a new version instead."""
    for value, name in ((pathway_id, "pathway_id"), (version, "version"), (reason, "reason"), (actor, "actor")):
        if not isinstance(value, str) or not value.strip():
            raise KnowledgeStoreError(f"Withdrawal needs a non-empty {name}.")
    conn.execute("BEGIN")
    try:
        cur = conn.execute(
            "UPDATE assessment_pathways SET is_withdrawn = 1, review_status = 'withdrawn'"
            " WHERE pathway_id = ? AND version = ? AND is_withdrawn = 0", (pathway_id, version))
        if cur.rowcount != 1:
            raise KnowledgeStoreError("No active pathway version with that id was found.")
        conn.execute(
            "INSERT INTO pathway_withdrawals(pathway_id, version, reason, withdrawn_by, withdrawn_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (pathway_id, version, reason, actor, datetime.now(timezone.utc).isoformat()))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
