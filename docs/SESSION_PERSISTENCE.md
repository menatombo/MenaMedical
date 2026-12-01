# Assessment session persistence

**Status: APPROVED by the technical lead and implemented for the synthetic
development prototype. Off by default.** Sessions exist only in memory and end
when the app closes unless persistence is enabled in the configuration **and**
the operator accepts the consent prompt shown when the app starts, for that
run only. Approved retention: 7 days by default, 30 days at most.

Scope: the offline Windows development prototype with synthetic, fictional
content only. This is not medical guidance and makes no claim of clinical
readiness. Real patient data must not be entered.

Constraints kept: local only; no cloud storage, telemetry, remote sync or
network access; no new third-party dependencies (Python standard library
`sqlite3`, `json`, `hashlib` only); no custom cryptography.

Code: `mena_medical/sessions/` (`store.py`, `codec.py`),
`mena_medical/ui/consent.py`. Tests: `tests/test_session_store.py`,
`tests/test_ui_sessions.py`, `tests/test_startup_consent.py`,
`tests/test_qa_session_store.py`.

---

## 1. Consent at startup and defaults

* Config: `"session_persistence_enabled": false` (default; the shipped
  `config/settings.json` states it explicitly). Setting it to `true` in
  `config/settings.local.json` only *allows* persistence. If the config does
  not allow it, no prompt is shown and nothing is ever saved.
* Startup consent prompt (interactive app only): when the config allows
  persistence, a modal dialog appears at launch. It carries the development
  and fictional-content warnings and explains where the file is stored
  (`sessions.sqlite3` in the local data folder, nothing sent anywhere), the
  retention period, how to delete one or all saved sessions, that deletion is
  not guaranteed physical erasure, that the file is not encrypted in this
  prototype, that the choice applies to this run only, and that actions are
  recorded as an unauthenticated local operator.
* **Decline is the default**: it has the initial keyboard focus and comes
  first in the Tab order; Escape and closing the window both decline. Tab
  moves to "Allow saving for this run"; Enter or Space activates the focused
  button. Declining keeps the run memory-only and writes nothing to disk.
* Consent applies to the current run only and is never remembered. There is
  no in-session opt-in; the picker shows the saving status. "Stop saving for
  this run" closes the store; saving can be turned on again only by
  restarting the app and accepting the prompt.
* The decision is recorded as a lifecycle note without personal data
  (`kind`, `mechanism`, UTC time): `persistence_consent_accepted` (also
  written to the store, in a `lifecycle_notes` table with the same bounded
  retention as sessions), `persistence_consent_declined` (kept in memory only,
  because declining writes nothing) and `persistence_stopped`.
* Headless paths are non-interactive and never save: `--status` and
  `--smoke-test` never show the prompt, whatever the config says (the smoke
  test reports "startup consent prompt shown: no").
* `--status` prints the current persistence state.

## 2. Storage format and schema

A separate SQLite file, `<data dir>/sessions.sqlite3` (the data folder is
gitignored; WAL/SHM/journal sidecars are gitignored too). It is kept apart from
the knowledge database because the knowledge database can be rebuilt from
fixtures and replaced in memory, while session data cannot be rebuilt and has
different retention and protection rules.

```sql
CREATE TABLE store_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- 'store_format' = '2', 'codec' = 'none-synthetic-dev', 'created_at'

CREATE TABLE sessions (
    session_id, pathway_id, pathway_version,
    definition_sha256,            -- exact pathway definition the session ran against
    content_class,                -- 'synthetic' | 'clinical'
    state_format,                 -- AssessmentState format (currently 2)
    lifecycle,                    -- 'in_progress' | 'complete'
    escalated,                    -- display hint only; never trusted on load
    created_at, updated_at, expires_at,
    event_count, head_hash,       -- hash-chain head
    codec, snapshot, snapshot_sha256);

CREATE TABLE session_events (
    session_id REFERENCES sessions ON DELETE CASCADE,
    seq,                          -- 1..n, PRIMARY KEY (session_id, seq)
    action, prev_hash,
    event_hash UNIQUE,            -- sha256(prev_hash, session_id, seq, stored payload)
    payload);                     -- one audit event, through the codec
-- Triggers: events are append-only (no UPDATE) and must be appended as
-- exactly MAX(seq)+1 (no gaps, duplicates or reordering).

CREATE TABLE lifecycle_notes (     -- consent decisions; no personal data
    note_id, kind,                 -- 'persistence_consent_accepted' | 'persistence_stopped'
    mechanism,                     -- 'startup_prompt' | 'operator_stop'
    recorded_at, expires_at);      -- same bounded retention as sessions
```

* Stored per session: session id, protocol (pathway) id and version, the
  definition hash, ordered events with sequence numbers and uniqueness,
  original answers, corrections, acknowledgments, escalation history,
  lifecycle state and the storage schema version.
* On load the escalation state is always rebuilt and checked by
  `AssessmentEngine.restore()`; the stored flag is only used for listings,
  and a summary row (pathway, version, lifecycle, escalated flag) that
  disagrees with the verified snapshot makes the session `corrupt`, so a
  damaged row can never hide an escalation.
* The hash chain detects truncated, reordered, duplicated or edited events and
  accidental corruption. It is an integrity check, not protection against
  someone who can rewrite the whole file.
* Reasons are structured codes; no free text is stored (section 9).

## 3. Versioning and protocol changes

* `store_format` versions the file (format 2 added `lifecycle_notes`; no
  format-1 stores were ever released outside development). A different format
  is reported and the file is left untouched; this build never downgrades or
  migrates it.
* `state_format` versions the serialised state. A session in another format is
  **blocked** (shown read-only where its events can be decoded).
* `definition_sha256` ties the session to the exact pathway text. If the same
  pathway id and version now has a different definition, the session opens
  **read-only** (`protocol_mismatch`): its events, including escalations, are
  listed, but it is never restored or re-evaluated against other content, and
  it cannot be re-saved. If the version is not available at all, it is
  **blocked**.
* Superseded and withdrawn versions follow the existing content-lifecycle rules
  once restored: progression is blocked, escalations stay visible, and
  "Restart on the current release" starts a new session with an audited
  notice. Answers are never copied into another version.
* Reference links are resolved fresh every time from stable ids; session data
  never embeds reference text.

## 4. Atomic writes and crash recovery

* Pragmas: `journal_mode=WAL`, `synchronous=FULL`, `foreign_keys=ON`,
  `secure_delete=ON`, `temp_store=MEMORY`.
* Every save is one `BEGIN IMMEDIATE` transaction: verify the stored chain,
  require that the new state *extends* the stored events (never rewrites
  them), append the new events, update the snapshot and counters, commit.
  Any failure rolls back; the previously saved copy is unchanged.
* A state is saved only after it passes full engine validation.
* The UI saves after each engine operation. If a save fails, the in-memory
  session is unaffected and the screen says it continues in memory only.
  Escalation state never changes because of a failed save.
* Recovery: SQLite's WAL recovery discards uncommitted work. Tests kill a
  writer process in the middle of a transaction and verify that the store
  reopens, passes `integrity_check`, and returns the last committed session.
* Damaged files are never repaired or deleted automatically. On open the
  store runs `quick_check` read-only and compares the schema (tables and the
  append-only / in-order triggers) with the exact schema of this format; a
  damaged file, a non-session SQLite file, a store whose safeguards were
  removed, or an unknown format is reported and left byte-for-byte untouched.
  Undecodable text in a damaged file is treated the same way.
* Creation is atomic: a complete store is built in a temporary file beside
  the target and moved into place only if no store exists yet (never
  overwriting). A second app instance therefore never sees a half-created
  store. Two instances may use one store; SQLite's write lock serialises
  saves, a busy store makes the save fail cleanly (the session continues in
  memory), and a stale or divergent writer can never shorten or rewrite a
  stored history.
* A zero-byte or foreign file at the store path is refused, not
  overwritten.

## 5. Deletion and retention

* Retention is bounded and **approved by the technical lead: 7 days by
  default, 30 days at most** (`session_retention_days`, recorded in the
  shipped `config/settings.json` and in `mena_medical/config.py`). Values
  outside 1–30, and anything that is not a whole number (text, decimals,
  booleans, lists, infinity), are rejected with a startup notice and the
  7-day default is used. The expiry is fixed when a session is first saved;
  later activity does not extend it. Expired sessions and lifecycle notes are
  purged whenever the store opens, including at app start even if persistence
  has since been disabled in config. Rows whose dates are unreadable, or whose
  expiry lies more than the maximum after creation (for example a damaged
  date), are treated as expired, so damage can never extend retention. There
  is no indefinite retention.
* "Delete all saved sessions" also removes the lifecycle notes.
* "Saved test sessions…" lists sessions (pathway, lifecycle, an
  "ESCALATION RECORDED" marker, last saved and expiry times in UTC) with
  Resume and Delete. "Delete all saved sessions…" is also offered. Both ask for
  confirmation and are keyboard reachable.
* After deletion the store runs `wal_checkpoint(TRUNCATE)`, `VACUUM` and
  another checkpoint, so deleted rows are not kept in the main file or WAL.

### Logical deletion versus physical erasure

Deleting in the app is **logical deletion**: the rows are removed from the
database, `secure_delete` overwrites freed pages, and VACUUM rebuilds the
file. That does not guarantee the bytes are physically gone:

* SSDs use wear levelling: overwriting a file writes new physical cells and the
  old ones remain until the drive's garbage collection erases them (TRIM helps
  but gives no guarantee or timing).
* The file system, Volume Shadow Copies / System Restore points, File History
  or other backups, and cloud-synced folders (for example a Desktop or
  Documents folder redirected to a sync service) may keep earlier copies.
* VACUUM writes a new copy of the file and the old pages are released to the
  file system, not wiped.

Physical erasure would need full-disk encryption with key destruction
(crypto-erase) or a device-level secure erase, plus control of backups. The
app does not claim it, and the UI says so.

## 6. Local data protection: DPAPI investigation

Current state: the only codec is `NullCodec` (`none-synthetic-dev`). It stores
payloads as-is and provides **no confidentiality**. It is acceptable only for
synthetic test data, the UI says the file is not encrypted, and the store
refuses it for any non-synthetic content gate. No encryption is implemented.

The codec seam (`SessionCodec`: `name`, `protects_data`, `encode`, `decode`)
exists from the start so that protection can be added without changing the
schema. The store records the codec name and refuses to open a file written
with a different codec.

**What Windows DPAPI is.** `CryptProtectData` / `CryptUnprotectData` (crypt32,
callable from the standard library through `ctypes`) protect small secrets
with keys derived from the Windows user's logon credentials (or the machine,
in machine scope). It is a key-protection service, **not database
encryption**.

**How it could be used.** Two options, both future work:

1. Protect each payload directly with DPAPI. No new dependency, but per-record
   overhead, and it protects only the payload column.
2. Generate a random data key, protect only that key with DPAPI, and encrypt
   payloads with a vetted authenticated-encryption construction (for example
   AES-GCM). Python's standard library has no AES, so this needs a maintained,
   reviewed cryptography library, which is a new dependency and needs
   approval. Writing our own cipher is not an option.

**What payload-level protection does not cover.**

* Metadata columns stay readable: session ids, pathway ids and versions,
  timestamps, lifecycle and the escalated flag. The flag alone reveals that an
  escalation happened.
* SQLite sidecar files: the WAL (`-wal`) and shared-memory (`-shm`) files, or a
  rollback journal (`-journal`) in other journal modes, contain page images
  of whatever was written, including metadata.
* Temporary files: sorting, index builds and VACUUM can use temporary storage.
  `temp_store=MEMORY` keeps SQLite temp data in memory, but the operating
  system can still page memory to `pagefile.sys` or `hiberfil.sys`.
* Backups and copies: shadow copies, File History, sync clients and manual
  copies of the data folder.
* Diagnostics: crash dumps (Windows Error Reporting) can contain decrypted
  process memory. App error messages never include answers or session
  contents, and the app writes no logs.

**DPAPI limitations.** Any process running as the same Windows user,
including malware, can decrypt. In machine scope, any user of the computer
can. An administrator resetting the user's password (rather than the user
changing it) can make user-scope data unrecoverable on standalone machines.
Data is tied to one profile and machine, with no portability, and non-Windows
builds would need another provider or must refuse to persist.

**Full-database alternatives.** SQLCipher or the SQLite Encryption Extension
encrypt every page, including sidecars, but are external components with
their own licensing and build requirements. Full-disk encryption (BitLocker)
covers the file, sidecars, temp files, page file and hibernation file at rest,
but not a running, logged-in session or copies on other media.

**Recommendation (not implemented).** Before any non-synthetic data:
full-disk encryption on the device, a protecting codec built on a vetted
library with a DPAPI-protected key (or a full-database encryption component),
the data folder excluded from sync and backup, and a reviewed crash-dump
policy. Each needs separate approval.

## 7. Preserving assessment events and escalation state

* The event log is append-only. Original answers, escalation triggers,
  corrections (`correct`, `escalation_cleared_by_correction`,
  `correction_reevaluated`, `correction_failed`), resolutions,
  acknowledgments and dismissals are stored exactly as the engine produced
  them.
* Only `AssessmentEngine` creates events. The store saves and returns them and
  never writes or edits escalation fields. The UI never calls the store to
  change escalation state.
* A restored escalated session shows the escalation banner (including
  "acknowledged — still active"). Read-only and blocked sessions show the
  escalations recorded in their events.

## 8. Load outcomes

| Outcome | When | What the operator sees |
|---|---|---|
| `ok` | Integrity checks and full `restore()` pass and the protocol content matches | The session resumes exactly where it was |
| `protocol_mismatch` | Same pathway id and version, different definition | Read-only: message, recorded events, escalation banner if any |
| `blocked` | Version unavailable, unknown session format, codec mismatch, or the session has expired or been deleted | Message; events read-only where decodable |
| `corrupt` | Hash chain, counts, snapshot hash or validation fail | Message; nothing is restored and nothing is changed |

## 9. Structured reasons and identity

* Correction and resolution reasons are codes: `accidental_selection`,
  `misunderstood_question`, `incorrect_information`,
  `newly_available_information`, `changed_circumstances`,
  `other_unspecified`. The UI offers them as radio buttons; there is no
  free-text field.
* The actor is recorded as `{"kind": "unauthenticated_local_operator",
  "label": "local operator (unauthenticated)", "verified": false}`. **The
  audit trail does not verify who used the app.**

## 10. Remaining decisions

* Choice of protecting codec or full-database encryption, and the dependency
  approval it needs, before any non-synthetic use.
* Whether a future build should offer per-session export, and in what format.
