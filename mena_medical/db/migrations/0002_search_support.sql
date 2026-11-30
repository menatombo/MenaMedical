-- Mena Medical schema v2: portable search support.
-- reference_search_text is always present and backs the lightweight LIKE
-- fallback when SQLite FTS5 is unavailable. The FTS5 index itself
-- (reference_fts) is a derived index built at runtime only when FTS5 is
-- detected, so the schema version does not depend on SQLite compile options.

CREATE TABLE reference_search_text (
    record_id     TEXT PRIMARY KEY REFERENCES reference_records(record_id),
    topic_id      TEXT NOT NULL REFERENCES topics(topic_id),
    content_class TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    haystack      TEXT NOT NULL
);
CREATE INDEX idx_reference_search_class ON reference_search_text(content_class);

CREATE TABLE app_metadata (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
