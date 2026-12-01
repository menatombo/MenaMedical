-- Mena Medical schema v4: offline reference navigation for assessment findings.
-- protocol_references holds versioned reference entries addressed by a stable
-- reference_id (never by display text). assessment_reference_links connects a
-- finding (a terminal node or an escalation of one pathway version) to the
-- reference_id and protocol_version it was authored against. Links do not use
-- a foreign key to protocol_references on purpose: a missing or incompatible
-- reference must remain representable so the UI can report it explicitly
-- instead of silently hiding it or substituting other text.

CREATE TABLE protocol_references (
    reference_id     TEXT NOT NULL,
    protocol_version TEXT NOT NULL,
    release_id       TEXT NOT NULL REFERENCES content_releases(release_id),
    content_class    TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    is_synthetic     INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    title            TEXT NOT NULL,
    body             TEXT NOT NULL,
    source_id        TEXT REFERENCES sources(source_id),
    source_revision  TEXT,
    review_status    TEXT NOT NULL CHECK (review_status IN
                         ('draft', 'in_review', 'reviewed', 'approved', 'rejected', 'withdrawn')),
    is_withdrawn     INTEGER NOT NULL DEFAULT 0 CHECK (is_withdrawn IN (0, 1)),
    created_at       TEXT NOT NULL,
    PRIMARY KEY (reference_id, protocol_version),
    CHECK ((content_class = 'synthetic') = (is_synthetic = 1)),
    CHECK (is_synthetic = 0 OR review_status <> 'approved'),
    CHECK (review_status <> 'approved' OR source_id IS NOT NULL),
    CHECK ((review_status = 'withdrawn') = (is_withdrawn = 1))
);

CREATE TABLE assessment_reference_links (
    pathway_id       TEXT NOT NULL,
    version          TEXT NOT NULL,
    finding_kind     TEXT NOT NULL CHECK (finding_kind IN ('terminal', 'escalation')),
    finding_id       TEXT NOT NULL,
    reference_id     TEXT NOT NULL,
    protocol_version TEXT NOT NULL,
    sort_order       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pathway_id, version, finding_kind, finding_id, reference_id),
    FOREIGN KEY (pathway_id, version) REFERENCES assessment_pathways(pathway_id, version)
);
CREATE INDEX idx_reference_links_finding ON assessment_reference_links(pathway_id, version, finding_kind, finding_id);

CREATE TRIGGER trg_protocol_reference_no_reinstate
BEFORE UPDATE OF is_withdrawn ON protocol_references
WHEN OLD.is_withdrawn = 1 AND NEW.is_withdrawn = 0
BEGIN
    SELECT RAISE(ABORT, 'withdrawn reference entries cannot be reinstated; publish a new protocol version');
END;
