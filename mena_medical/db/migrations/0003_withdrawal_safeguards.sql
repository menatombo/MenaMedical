-- Mena Medical schema v3: withdrawal records and safeguards.
-- Withdrawal is one-way: a withdrawn record or pathway version can never be
-- reinstated in place; a corrected item must be published as a new revision
-- or version (docs/CLINICAL_CONTENT_GOVERNANCE.md section 5).
-- Statements are split with sqlite3.complete_statement(), so trigger bodies
-- and string literals may contain semicolons.

CREATE TABLE pathway_withdrawals (
    withdrawal_pk INTEGER PRIMARY KEY AUTOINCREMENT,
    pathway_id    TEXT NOT NULL,
    version       TEXT NOT NULL,
    reason        TEXT NOT NULL,
    withdrawn_by  TEXT NOT NULL,
    withdrawn_at  TEXT NOT NULL,
    FOREIGN KEY (pathway_id, version) REFERENCES assessment_pathways(pathway_id, version)
);

CREATE TRIGGER trg_pathway_no_reinstate
BEFORE UPDATE OF is_withdrawn ON assessment_pathways
WHEN OLD.is_withdrawn = 1 AND NEW.is_withdrawn = 0
BEGIN
    SELECT RAISE(ABORT, 'withdrawn pathway versions cannot be reinstated; publish a new version');
END;

CREATE TRIGGER trg_record_no_reinstate
BEFORE UPDATE OF is_withdrawn ON reference_records
WHEN OLD.is_withdrawn = 1 AND NEW.is_withdrawn = 0
BEGIN
    SELECT RAISE(ABORT, 'withdrawn records cannot be reinstated; publish a new revision');
END;

INSERT INTO app_metadata(key, value) VALUES ('withdrawal_policy', 'one-way; replacements are new versions; sessions on withdrawn content are blocked');
