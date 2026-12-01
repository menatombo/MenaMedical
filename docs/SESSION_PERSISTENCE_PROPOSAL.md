# Assessment session persistence: design proposal

**Status: PROPOSAL, awaiting approval by the technical lead. Not implemented.**
Nothing in this document is built yet. Saved sessions may eventually hold
sensitive health information, so implementation waits until this design is
approved. Until then, assessment sessions exist only in memory and are lost
when the app closes.

Scope: the offline Windows development prototype. All content is still
synthetic and fictional. This is not medical guidance and makes no claim of
clinical readiness.

Hard constraints: local only. No cloud storage, no telemetry, no remote sync,
no network access, and no new third-party dependencies. Only the Python
standard library (`sqlite3`, `json`, `hashlib`, `ctypes` on Windows) is used.

---

## 1. Storage format and schema

**Proposal:** use a separate SQLite file, `sessions.sqlite3`, in the writable
data directory (default `<app root>/data`, which can be moved with
`--data-dir`). It is kept apart from the knowledge database because:

* the knowledge database can be rebuilt from shipped fixtures and may be
  replaced in memory. Session data cannot be rebuilt and must never be
  overwritten by a content reload;
* the two files need different retention, backup and protection rules.

The engine's audit log is already the source of truth (`AssessmentState`
plus its append-only `audit` events). Persistence stores the events
append-only, plus a validated snapshot for fast loading:

```sql
CREATE TABLE session_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- 'store_format' = '1', 'created_at', 'protection' = 'none' | 'dpapi-user'

CREATE TABLE sessions (
    session_id        TEXT PRIMARY KEY CHECK (length(session_id) = 32),
    pathway_id        TEXT NOT NULL,
    pathway_version   TEXT NOT NULL,
    definition_sha256 TEXT NOT NULL,      -- exact pathway definition the session ran against
    content_class     TEXT NOT NULL CHECK (content_class IN ('synthetic', 'clinical')),
    state_format      INTEGER NOT NULL,   -- AssessmentState STATE_FORMAT
    engine_version    TEXT NOT NULL,      -- app version that last wrote the row
    status            TEXT NOT NULL,      -- in_progress | complete | blocked | ended
    escalated         INTEGER NOT NULL CHECK (escalated IN (0, 1)),  -- derived, for listing only
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    retention_until   TEXT,               -- NULL = until the user deletes it
    snapshot          BLOB NOT NULL,      -- serialised state (optionally DPAPI-protected)
    snapshot_sha256   TEXT NOT NULL,      -- digest of the plaintext snapshot
    event_count       INTEGER NOT NULL
);

CREATE TABLE session_events (
    session_id  TEXT NOT NULL REFERENCES sessions(session_id),
    seq         INTEGER NOT NULL CHECK (seq >= 1),
    action      TEXT NOT NULL,            -- start, answer, escalation_triggered, correct, ...
    payload     BLOB NOT NULL,            -- one audit event, serialised (optionally protected)
    prev_hash   TEXT NOT NULL,            -- hash chain: sha256(prev_hash || payload plaintext)
    event_hash  TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);
-- Triggers reject UPDATE and DELETE on session_events. Rows go away only when
-- a whole session is deleted (see section 5), through one audited code path.
```

* `escalated` and `status` are display hints only. On load, escalation state
  is always rebuilt from the events and checked by
  `AssessmentEngine.restore()`. The stored flag is never trusted.
* The hash chain catches truncated, reordered or edited events. It does not
  stop a deliberate local attacker; DPAPI covers that (section 6).
* No free-text personal identifiers are collected. Correction reasons are free
  text, so the UI will warn the user not to type names or other identifying
  details.

## 2. Session and protocol versioning

Each session records `pathway_id`, `pathway_version`, `definition_sha256`,
`content_class`, `state_format` and `engine_version`.

* `store_format` (in `session_meta`) versions the database schema. It is
  migrated with the same numbered, transactional migration runner used for the
  knowledge database. A newer `store_format` than the build understands opens
  the store read-only and blocked, and never downgrades it.
* `state_format` versions the serialised `AssessmentState`. Converting an older
  format is an explicit, tested function. If no converter exists, the session
  is marked incompatible (section 7).
* `definition_sha256` ties the session to the exact pathway text. If the same
  pathway id and version now has a different hash, the session is treated as
  incompatible. This never happens silently.

## 3. Atomic persistence and crash recovery

* Use SQLite with `PRAGMA journal_mode=WAL`, `synchronous=FULL` and
  `foreign_keys=ON`. Every engine operation that returns a new state is
  persisted in **one transaction**. The transaction appends the new events
  (sequence numbers must be exactly `event_count+1..n`), replaces the
  snapshot, and updates `event_count`, `updated_at` and the digest. It commits
  in full or not at all.
* Write-ahead ordering: the UI shows the new state only after the commit
  succeeds. If the commit fails, the UI keeps showing the previous state with
  an explicit "could not be saved" notice. Escalation state can never appear
  to change because of a failed save.
* Recovery on start: run `PRAGMA integrity_check` (quick mode). For each
  session, rebuild the state from its events, check the hash chain, compare it
  with the snapshot, and call `AssessmentEngine.restore()`. If the snapshot
  and events disagree, the events win. The snapshot is rebuilt only when the
  events pass validation. If they do not, follow section 7.
* There is no in-place repair of damaged files. A damaged store is copied to
  `sessions.corrupt-<timestamp>.sqlite3` for inspection, never deleted, and
  the app starts with a new empty store and a visible notice.

## 4. Preserving assessment events and escalation state

* The event log is append-only (triggers block UPDATE and DELETE). Original
  answers, escalation events, corrections (`correct`, `escalation_resolved`,
  `correction_reevaluated`, `correction_failed`) and clearances are stored
  exactly as the engine produced them.
* Only `AssessmentEngine` creates events. The persistence layer stores and
  returns them and never writes or edits an escalation itself. The UI never
  calls the persistence layer to change escalation fields.
* A session with an active escalation stays marked escalated in every listing.
  It can be ended, but ending it does not clear the escalation from the
  record.

## 5. Session deletion and retention

* **Default retention (proposal): keep nothing longer than needed.** Completed
  or ended sessions are kept for a configurable period (proposed default: 30
  days, user-adjustable, with "do not keep sessions" available). After that
  they are deleted on the next start.
* **User deletion:** "Delete this session" and "Delete all sessions" remove the
  session rows and their events in one transaction. Then `PRAGMA
  wal_checkpoint(TRUNCATE)` runs, and `VACUUM` runs for delete-all, so freed
  pages do not stay in the file. Only a count and a timestamp are recorded in
  `session_meta`; no content is kept. Deletion asks for explicit confirmation
  and can be done entirely by keyboard.
* Deleting a session never touches the knowledge database or other sessions.
* The development build labels the store as test data. Because the content is
  synthetic, no real health information should be entered yet, and the UI will
  say so.

## 6. Privacy and local data protection

* The data stays in the user's local data directory. Nothing is transmitted.
  No analytics, crash upload or update check is added.
* **Option A (default proposal for the prototype):** plain SQLite in the user
  profile, protected by Windows account permissions. The UI says clearly that
  the file is not encrypted.
* **Option B (recommended before any real data):** Windows DPAPI
  (`CryptProtectData` / `CryptUnprotectData` through `ctypes`, scope
  CurrentUser, with an app-specific entropy value). It protects each snapshot
  and event payload, so the file cannot be read under another Windows account
  or on another machine. It needs no new dependency.
  Trade-offs: data cannot be recovered if the Windows profile is lost; there
  is no cross-machine portability; non-Windows builds would need a different
  provider or must refuse to persist. Metadata columns (ids, versions,
  timestamps, flags) stay plaintext so listing and recovery still work.
* No passphrase-based encryption is proposed. It would need a vetted
  cryptography library, which would be a new dependency.
* Logs never include answers, reasons or session contents.

## 7. Incompatible or corrupted sessions

A session is **incompatible** when its `state_format` or `store_format` is
unknown, its `definition_sha256` does not match, or its pathway version is not
available in the active content gate. A session is **corrupt** when the hash
chain, snapshot digest, DPAPI decryption or `restore()` validation fails.

* Neither kind of session is ever partly trusted or resumed. It is listed as
  "cannot be resumed", with the reason in plain words and with the last known
  escalation flag shown, because the safe assumption is that an escalation
  still applies.
* The only actions offered are "view read-only audit" (incompatible only, and
  only when the events can be decoded), "start a new session" and "delete".
* Corrupt rows are never changed automatically. A session-level problem marks
  only that session. A file-level problem uses the quarantine copy described
  in section 3.

## 8. Protocol changes between sessions

This reuses the existing withdrawal and supersession rules (see
`docs/CLINICAL_CONTENT_GOVERNANCE.md`):

* **Same version, still current:** the session can be resumed after full
  validation.
* **Superseded:** the session is blocked from progressing. It can be viewed,
  and "Restart on the current release" starts a new session that carries the
  earlier escalations as an audited notice (`restarted_from`). Answers are
  never copied into the new version automatically.
* **Withdrawn, no replacement:** the session is blocked. The user is pointed
  to the reference content and to emergency services.
* **Pathway definition changed under the same version id:** the session is
  incompatible (section 7). Silent reinterpretation is not allowed.
* **Linked reference entries changed:** reference links are resolved fresh
  each time with the stable reference id and protocol version. A changed or
  missing entry is shown as incompatible or missing. Session data never
  embeds reference text.

## 9. Testing plan (when approved)

Tests will cover: kill-during-commit simulation (fault injection between
statements), a truncated WAL, a flipped byte in a snapshot and in an event, a
reordered event, a wrong `definition_sha256`, a future `store_format`,
retention expiry, delete and vacuum (the deleted text must not be findable in
the file), a DPAPI round-trip and a wrong-user failure (Windows only), and
checks that no network access occurs and that UI failure states keep the
escalation banner.

## 10. Decisions requested

1. Separate `sessions.sqlite3` file (recommended) or tables inside the
   knowledge database.
2. Protection: Option A for the synthetic prototype, with Option B (DPAPI)
   required before any non-synthetic use (recommended), or Option B now.
3. Default retention period and whether "do not keep sessions" should be the
   default.
4. Whether correction reasons may contain free text, or should be chosen from
   a fixed list to reduce the risk of personal data.
