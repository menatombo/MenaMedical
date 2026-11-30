-- Mena Medical schema v1: knowledge, provenance, review and assessment storage.
-- Applied inside a single transaction by mena_medical/db/migrations.py.
-- Invariants enforced here (in addition to the repository layer):
--   * content_class is 'synthetic' or 'clinical', and is_synthetic must agree.
--   * Synthetic rows can never carry an 'approved' review status.
--   * Approved clinical records must link to a source.

CREATE TABLE content_releases (
    release_id      TEXT PRIMARY KEY,
    content_class   TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    is_synthetic    INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    label           TEXT NOT NULL,
    content_version TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('draft', 'candidate', 'published', 'withdrawn')),
    created_at      TEXT NOT NULL,
    notes           TEXT,
    CHECK ((content_class = 'synthetic') = (is_synthetic = 1))
);

CREATE TABLE sources (
    source_id       TEXT PRIMARY KEY,
    content_class   TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    is_synthetic    INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    title           TEXT NOT NULL,
    publisher       TEXT,
    url             TEXT,
    source_revision TEXT,
    section_locator TEXT,
    jurisdiction    TEXT,
    language        TEXT,
    license         TEXT,
    retrieved_at    TEXT,
    notes           TEXT,
    CHECK ((content_class = 'synthetic') = (is_synthetic = 1))
);

CREATE TABLE categories (
    category_id   TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    sort_order    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE topics (
    topic_id      TEXT PRIMARY KEY,
    category_id   TEXT NOT NULL REFERENCES categories(category_id),
    title         TEXT NOT NULL,
    aliases       TEXT NOT NULL DEFAULT '',
    sort_order    INTEGER NOT NULL DEFAULT 0,
    is_life_threatening_access INTEGER NOT NULL DEFAULT 0 CHECK (is_life_threatening_access IN (0, 1))
);

CREATE TABLE reference_records (
    record_id        TEXT PRIMARY KEY,
    topic_id         TEXT NOT NULL REFERENCES topics(topic_id),
    release_id       TEXT NOT NULL REFERENCES content_releases(release_id),
    content_class    TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    is_synthetic     INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    title            TEXT NOT NULL,
    body             TEXT NOT NULL,
    source_id        TEXT REFERENCES sources(source_id),
    current_revision INTEGER NOT NULL DEFAULT 1 CHECK (current_revision >= 1),
    review_status    TEXT NOT NULL CHECK (review_status IN
                         ('draft', 'in_review', 'reviewed', 'approved', 'rejected', 'withdrawn')),
    is_withdrawn     INTEGER NOT NULL DEFAULT 0 CHECK (is_withdrawn IN (0, 1)),
    jurisdiction     TEXT,
    language         TEXT NOT NULL DEFAULT 'en',
    sort_order       INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    CHECK ((content_class = 'synthetic') = (is_synthetic = 1)),
    CHECK (is_synthetic = 0 OR review_status <> 'approved'),
    CHECK (review_status <> 'approved' OR source_id IS NOT NULL),
    CHECK ((review_status = 'withdrawn') = (is_withdrawn = 1))
);
CREATE INDEX idx_reference_records_topic ON reference_records(topic_id, content_class, sort_order);

CREATE TABLE content_revisions (
    revision_pk   INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id     TEXT NOT NULL REFERENCES reference_records(record_id),
    revision      INTEGER NOT NULL CHECK (revision >= 1),
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    source_id     TEXT REFERENCES sources(source_id),
    change_note   TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    UNIQUE (record_id, revision)
);

CREATE TABLE reviewers (
    reviewer_id    TEXT PRIMARY KEY,
    is_synthetic   INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    display_name   TEXT NOT NULL,
    qualification  TEXT NOT NULL,
    license_or_registration TEXT,
    jurisdiction   TEXT,
    conflicts_of_interest TEXT,
    added_at       TEXT NOT NULL
);

CREATE TABLE clinical_reviews (
    review_pk     INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id     TEXT NOT NULL REFERENCES reference_records(record_id),
    revision      INTEGER NOT NULL,
    reviewer_id   TEXT NOT NULL REFERENCES reviewers(reviewer_id),
    decision      TEXT NOT NULL CHECK (decision IN ('approved', 'changes_requested', 'rejected')),
    reviewed_at   TEXT NOT NULL,
    notes         TEXT
);

CREATE TABLE content_withdrawals (
    withdrawal_pk INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id     TEXT NOT NULL REFERENCES reference_records(record_id),
    revision      INTEGER NOT NULL,
    reason        TEXT NOT NULL,
    withdrawn_by  TEXT NOT NULL,
    withdrawn_at  TEXT NOT NULL,
    replacement_record_id TEXT REFERENCES reference_records(record_id)
);

CREATE TABLE assessment_pathways (
    pathway_id      TEXT NOT NULL,
    version         TEXT NOT NULL,
    release_id      TEXT NOT NULL REFERENCES content_releases(release_id),
    content_class   TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    is_synthetic    INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    title           TEXT NOT NULL,
    start_node_id   TEXT NOT NULL,
    review_status   TEXT NOT NULL CHECK (review_status IN
                        ('draft', 'in_review', 'reviewed', 'approved', 'rejected', 'withdrawn')),
    is_withdrawn    INTEGER NOT NULL DEFAULT 0 CHECK (is_withdrawn IN (0, 1)),
    definition_json TEXT NOT NULL,
    definition_sha256 TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (pathway_id, version),
    CHECK ((content_class = 'synthetic') = (is_synthetic = 1)),
    CHECK (is_synthetic = 0 OR review_status <> 'approved'),
    CHECK ((review_status = 'withdrawn') = (is_withdrawn = 1))
);

CREATE TABLE assessment_nodes (
    pathway_id   TEXT NOT NULL,
    version      TEXT NOT NULL,
    node_id      TEXT NOT NULL,
    node_type    TEXT NOT NULL CHECK (node_type IN ('question', 'terminal')),
    prompt       TEXT NOT NULL,
    answer_type  TEXT CHECK (answer_type IS NULL OR answer_type IN ('choice', 'boolean', 'integer')),
    allow_unknown INTEGER NOT NULL DEFAULT 0 CHECK (allow_unknown IN (0, 1)),
    is_critical  INTEGER NOT NULL DEFAULT 0 CHECK (is_critical IN (0, 1)),
    PRIMARY KEY (pathway_id, version, node_id),
    FOREIGN KEY (pathway_id, version) REFERENCES assessment_pathways(pathway_id, version)
);

CREATE TABLE assessment_options (
    pathway_id   TEXT NOT NULL,
    version      TEXT NOT NULL,
    node_id      TEXT NOT NULL,
    option_value TEXT NOT NULL,
    label        TEXT NOT NULL,
    sort_order   INTEGER NOT NULL,
    PRIMARY KEY (pathway_id, version, node_id, option_value),
    FOREIGN KEY (pathway_id, version, node_id) REFERENCES assessment_nodes(pathway_id, version, node_id)
);

CREATE TABLE assessment_transitions (
    pathway_id    TEXT NOT NULL,
    version       TEXT NOT NULL,
    from_node_id  TEXT NOT NULL,
    priority      INTEGER NOT NULL,
    predicate_json TEXT NOT NULL,
    to_node_id    TEXT NOT NULL,
    PRIMARY KEY (pathway_id, version, from_node_id, priority),
    FOREIGN KEY (pathway_id, version, from_node_id) REFERENCES assessment_nodes(pathway_id, version, node_id),
    FOREIGN KEY (pathway_id, version, to_node_id) REFERENCES assessment_nodes(pathway_id, version, node_id)
);

CREATE TABLE assessment_escalations (
    pathway_id    TEXT NOT NULL,
    version       TEXT NOT NULL,
    escalation_id TEXT NOT NULL,
    priority      INTEGER NOT NULL,
    predicate_json TEXT NOT NULL,
    target_node_id TEXT NOT NULL,
    reason        TEXT NOT NULL,
    PRIMARY KEY (pathway_id, version, escalation_id),
    FOREIGN KEY (pathway_id, version, target_node_id) REFERENCES assessment_nodes(pathway_id, version, node_id)
);
