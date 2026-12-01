# Mena Medical — Architecture

Status: engineering prototype (2026-11-30). Not clinically validated. All
content in this build is synthetic test material. This document records the
architecture as implemented and the decisions taken to implement it.

## 1. Architectural decisions (ADR summary)

| # | Decision | Rationale |
|---|---|---|
| ADR-1 | Reference-first: the reference and deterministic engine are the product; AI is optional and subordinate. | Emergency access must never wait on a model. |
| ADR-2 | Python standard library + Tkinter/ttk + SQLite (`sqlite3`). No other runtime dependencies. | Portability to low-end Windows laptops; auditability. |
| ADR-3 | SQLite is the canonical store; versioned SQL migrations; FTS5 when present, LIKE fallback otherwise, with identical matching semantics. | Single file, transactional, inspectable; works on SQLite builds without FTS5. |
| ADR-4 | Pathways are declarative JSON validated into typed objects; predicates use an allowlist of 11 operators. | No eval, no code, no SQL fragments, no model-generated rules. |
| ADR-5 | A single `ContentGate` decides which content class is readable; it fails closed to synthetic. | Synthetic fixtures and approved clinical content cannot mix or be enabled by a missing value. |
| ADR-6 | Inference sits behind an `InferenceAdapter` interface; this build ships only `UnavailableInferenceAdapter`. | The model can be added later without touching reference/engine code. |
| ADR-7 | All paths resolve from the application root; only the writable data folder is relocatable. | Portable one-folder deployment; no CWD, profile or cache dependence. |
| ADR-8 | Synthetic fixtures are imported into a writable dev database at startup; damaged databases are bypassed (in-memory rebuild), never deleted. | Startup resilience without destroying evidence. |

## 2. Components and responsibilities

| Component | Module | Responsibility |
|---|---|---|
| Launcher | `run_mena_medical.py`, `mena_medical/cli.py` | Puts the app root on `sys.path`, parses `--status`, `--smoke-test`, `--data-dir`. |
| Paths | `mena_medical/paths.py` | `AppPaths`: app root, shipped resources, writable data dir (explicit > `MENA_MEDICAL_DATA_DIR` > settings `data_dir` > `<root>/data`). |
| Settings & gate | `mena_medical/config.py` | Loads `config/settings.json` + `config/settings.local.json`, allowlisted keys, strict types; `ContentGate`. |
| Storage | `mena_medical/db/` | `open_database` (integrity check, FK on, explicit transactions), `migrations.py` + `migrations/*.sql`, `fixtures.py` (validated synthetic import). |
| Repository | `mena_medical/content/repository.py` | Only read path to content; binds gate parameters into every query; search (FTS5 / fallback); pathway loading. |
| Search helpers | `mena_medical/content/search.py` | FTS5 detection, tokenisation, safe MATCH/LIKE construction. |
| Assessment engine | `mena_medical/assessment/` | `definition.py` (parser/validator/predicates), `engine.py` (state machine, escalation, audit). |
| Inference boundary | `mena_medical/inference/` | `InferenceAdapter`, `UnavailableInferenceAdapter`, read-only model file inspection. |
| Services | `mena_medical/services.py` | Wires everything; degradation order; `StatusReport` for the UI. |
| UI | `mena_medical/ui/app.py` | Home screen, topic views, search results, banners and indicators. Reads only through services. The content area scrolls, and the focused widget is scrolled into view, so long screens stay keyboard reachable at any window size or font scale. |
| Startup consent | `mena_medical/ui/consent.py` | Modal, keyboard-accessible consent prompt for optional session saving, shown only by the interactive app when the config allows persistence. Decline is the default. |
| Assessment UI | `mena_medical/ui/assessment_view.py` | Synthetic test assessment screens: pathway picker, question/answer controls (incl. not-sure/unknown), escalation banner, missing information, terminal and blocked-content views, reset/restart and reassessment. Changes state only via engine APIs; no inference. |

```mermaid
flowchart TB
  subgraph UI["Tkinter UI (mena_medical/ui)"]
    Home[Home: branding, dev warning, search, topic grid, status, AI indicator]
    Topic[Topic reference view]
    Results[Search results]
    Assess[Synthetic test assessment screens]
  end
  subgraph Core["Application core"]
    Services[AppServices + StatusReport]
    Gate[ContentGate - fails closed to synthetic]
    Repo[ContentRepository]
    Engine[AssessmentEngine]
    Adapter[InferenceAdapter - Unavailable in this build]
  end
  subgraph Data["Local files under the app root"]
    Fixtures[(knowledge/fixtures/*.json - synthetic)]
    Migs[(mena_medical/db/migrations/*.sql)]
    DB[(data/mena_medical_dev.sqlite3)]
    Model[(models/... .gguf - optional)]
  end
  Home --> Services
  Topic --> Services
  Results --> Services
  Assess -->|engine APIs only| Services
  Services --> Gate
  Services --> Repo
  Services --> Engine
  Services --> Adapter
  Repo --> DB
  Engine -->|pathway loader| Repo
  Fixtures -->|validated import| DB
  Migs --> DB
  Adapter -.->|header read only| Model
```

## 3. Reference-first operation

* Startup performs no network access, needs no account, API key, model or
  runtime, and reaches the home screen without onboarding or a loading
  screen.
* The topic tile grid is also rendered from a static navigation list if the
  database is unavailable, so the layout never disappears; topic views then
  state that content is unavailable.
* The status line reflects actual checks: reference ready / unavailable,
  search mode (`fts5` or `basic`), file vs. temporary in-memory database.
  The AI line is separate and labelled optional.

## 4. Deterministic assessment engine

* Authoring format: JSON (`knowledge/schema/assessment-pathway.schema.json`),
  validated by `parse_pathway`, which rejects unknown fields, unknown
  references, type mismatches, missing/misplaced default branches, duplicate
  priorities, unreachable nodes, cycles, non-critical escalation targets,
  unconditional escalations, and critical nodes leading to non-critical ones.
* Predicates: `always, eq, neq, in, gte, lte, answered, unknown, all, any, not`
  dispatched through a fixed table, evaluated in **three-valued (Kleene)
  logic** (`Truth.TRUE / FALSE / UNKNOWN`; `Truth` cannot be used as a Python
  bool, so it cannot be collapsed by accident):

  | Operator | Result |
  |---|---|
  | `eq, neq, in, gte, lte` | UNKNOWN when the answer is missing or `unknown`; otherwise TRUE/FALSE (strict typing: `True` ≠ `1`) |
  | `answered` | TRUE iff a known (non-`unknown`) answer is recorded — two-valued by design |
  | `unknown` | TRUE iff the explicit `unknown` answer is recorded — two-valued by design |
  | `not` | T→F, F→T, **U→U** |
  | `all` (and) | any F → F; else any U → U; else T |
  | `any` (or) | any T → T; else any U → U; else F |
  | `always` | T |

  Consequences: `not(eq(q, x))` and `neq(q, x)` are UNKNOWN, never TRUE, when
  `q` is unknown or missing, so negation cannot turn missing data into a
  match.
* Transitions: only a TRUE predicate is taken. UNKNOWN transitions are skipped
  (never treated as a match), the engine follows the next transition and
  finally the mandatory `always` default, and records a
  `transition_unresolved` audit event naming the questions; those questions
  appear in `Evaluation.missing_information`.
* Escalations: TRUE always escalates. Each escalation must declare
  `on_unknown` (a clinical-review decision, never an engineering default):
  `"escalate"` — UNKNOWN escalates once one of its questions has been
  reached (audit `basis: "unknown"`); `"flag"` — UNKNOWN does not escalate but
  is listed in `Evaluation.unresolved_escalation_checks`. An escalation can be
  cleared only when its predicate is FALSE (not UNKNOWN), and only if its own
  clearance policy allows it (below).
* Per-condition clearance policy (never a global or user-facing setting).
  Each escalation **must** declare `clearance` explicitly:
  `auto_on_correction` (a correction of an erroneous input may clear it once
  its condition is FALSE) or `not_auto_clearable` (no correction or resolution
  ever clears it; it stays for the session). There is no implicit default: a
  condition without `clearance` rejects the whole pathway, the knowledge
  package fails to load and assessments are switched off (fail closed). Every
  fictional condition in the shipped fixtures declares it. Real protocols
  will need clinically validated clearance policies. An escalation
  may also declare `dismissal`: `not_permitted` (default) or
  `protocol_defined`; the latter is accepted for synthetic content only. The
  synthetic houseplant pathway includes `esc_soggy`, a not-auto-clearable test
  condition.
* Interface:

```python
engine = AssessmentEngine(repository.load_pathway_for_engine, repository.pathway_status)
state = engine.restore(saved_dict)                            # full structural + semantic validation
state = engine.start(workflow_id, content_version)
state = engine.submit(state, question_id, answer)            # current question only
state = engine.reassess(state, {question_id: answer, ...})   # situation changed
# Four distinct, separately audited operations (actor = structured Actor, reason = reason code)
result = engine.request_correction(state, question_id, answer_or_RETRACT, reason_code, actor)  # 1. correction
state = result.state   # result.outcome: applied | blocked | failed; still_active / cleared / retained / newly_triggered
state = engine.resolve_escalation(state, escalation_id, reason_code, actor)   # 2. resolution (engine API only)
state = engine.acknowledge_escalation(state, escalation_id, actor)            # 3. acknowledgment (never clears)
state = engine.dismiss_escalation(state, escalation_id, reason_code, actor)   # 4. dismissal (protocol-defined only)
state = engine.reset(state)                                   # new session, prior escalations recorded
state = engine.restart_on_current(state)                      # superseded content: new session on current version
engine.invalidate(pathway_id=None, version=None)              # drop cached definitions
ev = engine.evaluate(state)  # node, prompt, options, status, escalated, reasons, missing info, allowed actions,
                             # protocol ids, findings (("terminal", node_id) / ("escalation", escalation_id))
links = repository.resolve_finding_references(pathway_id, version, kind, finding_id, declared_ids)
```

* The four operations and their audit events:

  | Operation | Purpose | Audit events | Can remove an active escalation? |
  |---|---|---|---|
  | Correction (`request_correction`) | An input was recorded wrongly | `correct`, then `escalation_cleared_by_correction` (per cleared id), `correction_reevaluated`; on failure only `correction_failed` | Only if the reason code is an erroneous-input code (`accidental_selection`, `misunderstood_question`, `incorrect_information`), the condition is `auto_on_correction`, refers to a corrected question and is now definitely FALSE |
  | Resolution (`resolve_escalation`) | A finding that was valid when recorded no longer applies (new information, changed circumstances) | `escalation_resolved` | Only if the condition is definitely FALSE and `auto_on_correction`; refused for `not_auto_clearable`. Reason must be `newly_available_information`, `changed_circumstances` or `other_unspecified`. Not offered in the UI |
  | Acknowledgment (`acknowledge_escalation`) | Someone has seen the escalation | `escalation_acknowledged` | **Never** |
  | Dismissal (`dismiss_escalation`) | Override defined by the protocol itself | `escalation_dismissed` | Only if the condition declares `dismissal: protocol_defined` (synthetic only today). Not reachable from the UI; a dismissed escalation does not re-trigger in that session |

* Correction details: input problems (unknown reason code, unstructured or
  "verified" actor, a question never answered, an invalid or unchanged
  answer) raise and record nothing. Otherwise the original answer and
  escalation events are left untouched and a separate `correct` event
  (timestamp, reason code, actor, prior and new value) is appended. TRUE or
  UNKNOWN conditions keep an escalation active, so unknown, missing or
  withdrawn (`RETRACT`) answers are never treated as negative findings, and
  the session stays escalated while any active condition still requires it.
  A FALSE condition that is kept because of its clearance policy or a
  non-erroneous reason code is listed as `retained`. New conditions trigger as
  usual. The result must pass `restore()` as a post-condition. If the content
  is not current, the outcome is `blocked`; if anything raises during
  re-evaluation, the outcome is `failed`. In both cases only a
  `correction_failed` event is appended and answers, position and escalation
  state are exactly as before.
* Actors are structured: `{"kind": "unauthenticated_local_operator",
  "label": ..., "verified": false}` (`mena_medical/assessment/audit.py`). It is
  the only kind today and cannot be marked verified; new kinds can be added to
  `ACTOR_KINDS` with their own verification metadata once authentication
  exists. **The audit trail does not establish verified human identity**, and
  the UI says so.
* Reasons are structured codes (`accidental_selection`,
  `misunderstood_question`, `incorrect_information`,
  `newly_available_information`, `changed_circumstances`,
  `other_unspecified`). No free text is collected or stored.
* Reference navigation: `evaluate()` lists findings by stable id. The
  repository resolves them offline through `assessment_reference_links`
  (pathway, version, finding kind and id, reference id, protocol version) and
  `protocol_references` (reference id + protocol version, release, source,
  source revision), always inside the active content gate. Each link comes
  back as `available` (with text), or as `missing`, `incompatible` (protocol
  version or release mismatch), `withdrawn` or `unlinked` (the definition
  names an id with no link row). Every status except `available` carries an
  explicit message and no text. Nothing is generated or substituted.

* Escalations are evaluated before ordinary transitions, take the highest
  priority target, and are sticky: later answers, reassessment and
  acknowledgment never clear them; only the engine's audited correction,
  resolution or protocol-defined dismissal can, under the rules above. States are immutable from the caller's view
  (each call returns a new state) and serialisable (`to_dict`).
* Restoring saved state: `AssessmentState.from_dict` checks structure — exact
  key set, `state_format == 2`, 32-hex `session_id`, status, answer types
  (str/bool/int; no float/None), unique path and flag lists, every audit event
  (known action, exact per-action key set, field types, `seq` = position,
  first event `start`). `AssessmentEngine.restore` additionally requires: the
  pathway/version loads; `current_node` exists and status matches it; answers
  are valid for their questions and equal the answers reconstructed from the
  audit log; the path holds only answered questions; escalation ids exist and
  active/cleared flags equal a replay of the audit log (clearing a
  not-auto-clearable escalation, dismissing one without a dismissal policy,
  acknowledging an inactive one, an unknown reason code or a "verified" actor
  are all rejected); an escalated state is
  at a critical node; a non-escalated state has no escalation that should have
  fired and its node/path equal a deterministic replay of its answers. Any
  failure raises `StateValidationError`; no partially trusted state is ever
  returned.
* Content currency: before every `start/submit/reassess/request_correction/
  resolve_escalation/dismiss_escalation/reset` the engine asks the status provider whether the
  version is `active`, `withdrawn`, `superseded` or `missing` (provider errors
  or malformed results count as not active). Non-active versions are dropped
  from the cache, progression raises `PathwayNotCurrentError`, and `evaluate`
  returns a blocked view (notice instead of the step prompt, no options,
  escalation flags and reasons preserved, allowed action
  `restart_on_current_release` or `end_session`). Rules:
  CLINICAL_CONTENT_GOVERNANCE.md §5a.
* A terminal node is reported as "end of this pathway", never as safe or all
  clear; unknown answers are listed as missing information.
* UI integration (synthetic only): the home screen offers "Synthetic test
  assessment" (Ctrl+T). The picker lists only pathways the gated repository
  reports as current (`list_current_pathways`) and refuses a pathway whose
  content class differs from the gate. Every screen is rendered from
  `evaluate()`; the UI keeps only the latest state returned by an engine call
  and passes it back (`start`, `submit`, `reassess`, `reset`,
  `restart_on_current`). Answers are converted to typed values and validated
  by the engine; invalid input leaves the state unchanged. While escalated, a
  persistent banner with the reasons is shown on every assessment screen; the
  UI has no control that clears an escalation. Terminal screens show "End of
  this pathway … not a confirmation" and never reassurance wording. Blocked
  (withdrawn/superseded) sessions show the notice and only the allowed action.
  The development banner, the synthetic-content strip and a
  "fictional test pathway" notice are on every assessment screen. The
  assessment module does not use the inference adapter. Keyboard: Tab/arrows
  move, number keys pick an option, Enter submits, Ctrl+R resets, Esc goes
  home.
* Correction UI: "Correct a recorded answer…" opens a list of recorded
  answers, then a form with the answer controls, a "withdraw this answer"
  option and one required reason chosen from radio buttons (the six codes;
  there is no free-text field; Enter submits). The UI calls only
  `request_correction` and shows the engine's message and decision. It never
  evaluates conditions and never hides the banner itself.
* Acknowledgment UI: while escalated, "Acknowledge escalation (it stays
  active)" calls `acknowledge_escalation`; the banner then says
  "Acknowledged — the escalation is still active." The UI has no resolution or
  dismissal control (enforced by an AST test). Screens that record an action
  state that actions are recorded as an unauthenticated local operator and
  that the audit trail does not verify who used the app.
* Reference UI: terminal and escalated screens list "Open reference …" buttons
  for available links and visible warning lines for missing, incompatible,
  withdrawn or unlinked ones. The reference view shows the reference id,
  protocol version, release, source and source revision, keeps all warnings
  and the escalation banner, and "Back to assessment" (Backspace) re-renders
  the unchanged session state. The picker offers "Return to the current test
  session" after Esc.

```mermaid
stateDiagram-v2
  [*] --> InProgress: start
  InProgress --> InProgress: submit (transition)
  InProgress --> Complete: submit (terminal)
  InProgress --> Escalated: escalation predicate true
  Complete --> Escalated: reassess / correct triggers escalation
  Escalated --> Escalated: submit / reassess / correct (flag stays)
  Escalated --> Escalated: acknowledge_escalation (never clears)
  Escalated --> InProgress: request_correction (erroneous input; every condition auto-clearable and FALSE)
  Escalated --> Escalated: request_correction (condition true/unknown, not auto-clearable, non-erroneous reason, or failure)
  Escalated --> InProgress: resolve_escalation (condition FALSE and auto-clearable; engine API only)
  Escalated --> InProgress: dismiss_escalation (protocol-defined policy only; engine API only)
  InProgress --> [*]: reset (new session)
  Complete --> [*]: reset
  Escalated --> [*]: reset (prior escalation recorded)
```

## 5. SQLite knowledge storage and retrieval

* Schema v1 (`0001_initial_schema.sql`): `content_releases`, `sources`,
  `categories`, `topics`, `reference_records`, `content_revisions`,
  `reviewers`, `clinical_reviews`, `content_withdrawals`,
  `assessment_pathways`, `assessment_nodes`, `assessment_options`,
  `assessment_transitions`, `assessment_escalations`.
  Schema v2 (`0002_search_support.sql`): `reference_search_text`,
  `app_metadata`. Schema v3 (`0003_withdrawal_safeguards.sql`):
  `pathway_withdrawals` and triggers that make withdrawal one-way for
  pathways and records. Schema v4 (`0004_reference_links.sql`):
  `protocol_references` (versioned reference entries keyed by stable
  `reference_id` + `protocol_version`, with release, source and source
  revision; one-way withdrawal trigger) and `assessment_reference_links`
  (finding to reference id and protocol version; deliberately no foreign key
  to the entries, so missing references stay representable and are reported).
* Reference coverage is validated when a knowledge package loads
  (`validate_link_fixtures`), and loading **fails closed**: every reference id
  and protocol version must be well formed; every link must name an existing
  finding and an existing reference entry with the exact protocol version
  (unknown ids and incompatible versions are rejected); every escalation and
  every substantive end point needs at least one link. Only administrative end
  points (reason `cancellation`, `withdrawal` or `technical_failure`) may be
  listed in `coverage_exceptions`; escalations, critical end points and end
  points that declare `protocol_ids` can never be exempt. If validation fails
  nothing is loaded and assessments are reported unavailable. The link table
  still has no foreign key, so drift after load (a reference removed or
  withdrawn later) is reported at runtime as `missing`/`withdrawn`; it never
  removes or hides an escalation. Tests simulate that drift after a validated
  load instead of shipping a broken package.
* Migration files are split into statements with
  `sqlite3.complete_statement()` (SQLite's own tokenizer), so trigger bodies
  and semicolons inside string literals, quoted identifiers and comments are
  handled; a file ending in an incomplete statement is refused. All statements
  of one migration run in one transaction (`executescript` is not used because
  it commits implicitly). Versions are tracked in `schema_migrations` and mirrored in
  `PRAGMA user_version`; newer-than-known databases are refused untouched.
* CHECK constraints: `content_class`/`is_synthetic` agree; synthetic rows can
  never be `approved`; approved records require a source; withdrawn status and
  flag agree. Foreign keys are enforced.
* The FTS5 index `reference_fts` is a derived index rebuilt at startup when
  FTS5 is detected; otherwise `reference_search_text` + parameterised `LIKE`
  is used. Both use the same semantics: text and queries are split into
  tokens of Unicode letters/digits (`[^\W_]+`) and lowercased in Python; the
  index stores that normalised token string (FTS5 tokenizer `unicode61
  remove_diacritics 0`); every query token must be a **prefix of some token**
  (`"tok"*` / `LIKE '% tok%'` on `' tok1 tok2 '`); diacritics are significant;
  results are ordered by topic then record order (no bm25 ranking, so both
  paths return identical lists). Topic title/alias matching uses the same
  rule in Python. Parity is tested by running the same queries against both
  paths and a pure-Python oracle (`tests/test_search_parity.py`).
* All SQL uses bound parameters for values. The only formatted SQL fragments
  are fixed internal strings (column lists, gate clauses, table names from a
  constant tuple, an integer `user_version`).
* Mapping to the originally planned entity names: `conditions`→`topics`,
  `workflows`→`assessment_pathways`, `assessment_questions/options/rules`→
  `assessment_nodes/options/transitions/escalations`, `protocols` and
  `protocol_steps`→`reference_records` + `content_revisions` (protocol step
  tables deferred until reviewed content exists), `sources`, `clinical_reviews`,
  `content_releases`. `contraindications` and `rag_passages` are deferred
  until reviewed content exists.

## 5a. Optional session persistence (approved; off by default)

* Separate SQLite file `<data dir>/sessions.sqlite3` (the data folder is
  gitignored), never the knowledge database. Package `mena_medical/sessions/`.
* Session-only by default. Persistence needs **both**
  `"session_persistence_enabled": true` in config **and** consent in the
  startup prompt of the interactive app (`ui/consent.py`), for that run only.
  Decline is the default (initial focus, Escape, window close) and keeps the
  run memory-only. There is no in-session opt-in. The decision is a lifecycle
  note without personal data (`AppServices.lifecycle_notes`; accepted consent
  is also stored in `lifecycle_notes`). `--status` and `--smoke-test` never
  prompt and never save. Until consent no file is created. Retention
  (approved): `session_retention_days`, default 7, maximum 30, out-of-range
  values rejected in favour of the default; fixed from creation; expired
  sessions and notes are purged whenever the store opens, including at
  startup when persistence has since been disabled.
* Schema (`store_format` 2): `store_meta` (format, codec, created);
  `lifecycle_notes` (consent decisions);
  `sessions` (session id, pathway id and version, stored pathway definition
  hash, content class, state format, lifecycle, escalated flag, created /
  updated / expires timestamps, event count, head hash, codec, snapshot and
  snapshot hash); `session_events` (PK `(session_id, seq)`, UNIQUE
  `event_hash`, `prev_hash`, action, payload). Triggers make events
  append-only and reject gaps, duplicates and out-of-order sequence numbers.
  Events form a SHA-256 hash chain over the stored bytes; load verifies the
  chain, the count, the head and the snapshot, then runs full engine
  `restore()`. The chain detects corruption, truncation and reordering; it is
  not protection against someone who can rewrite the whole file.
* Writes: one `BEGIN IMMEDIATE` transaction per save, WAL with
  `synchronous=FULL`, `secure_delete=ON`, `temp_store=MEMORY`. A save must
  pass engine validation and must extend (never rewrite) the stored history.
  Interrupted writes roll back to the last committed state (tested with an
  in-process failure and a killed writer process).
* Load results: `ok` (restored); `protocol_mismatch` (the stored definition
  hash differs from the loaded pathway version: events are shown read-only and
  the session is never re-evaluated against other content); `blocked` (the
  version is unavailable, or the session or codec format is unknown);
  `corrupt` (integrity failure, including a summary row that disagrees with
  the verified snapshot). A damaged store file, a store whose schema or
  triggers differ from this format, or a newer storage format is reported and
  left untouched. Stores are created atomically (temporary file moved into
  place only if none exists), so concurrent instances never see a partial
  store.
* Codec seam: every stored payload passes through a `SessionCodec`. The only
  codec is `NullCodec` (`none-synthetic-dev`), which provides no
  confidentiality and is refused for non-synthetic content. See
  `SESSION_PERSISTENCE.md` for the protection investigation.
* Deletion: delete one or all saved sessions (with confirmation), followed by
  a WAL checkpoint and VACUUM. This is logical deletion, not guaranteed
  physical erasure.
* A failed save never changes the in-memory session; the screen says the
  session continues in memory only.

## 6. Optional local LLM integration

* Target: gpt-oss-20b (MXFP4 GGUF, present locally) via a separately launched
  llama.cpp server (b12774 binaries present), 127.0.0.1 only, `--offline`.
* This build: `build_inference_adapter` inspects the first 64 bytes of the
  model file (missing / LFS pointer / GGUF) and always returns
  `UnavailableInferenceAdapter`. No process is started.
* Contract for future adapters: input is a question plus copies of approved
  passages and a read-only assessment summary; output is
  `ExplanationResult(text, cited_record_ids, is_model_generated=True)`.
  Adapters hold no reference to the engine, repository or database.

## 7. Separation of clinical content, logic and generated text

```mermaid
flowchart LR
  A[Reviewed content<br/>sources, revisions, reviews] -->|gate: approved + pinned release| R[Repository]
  S[Synthetic fixtures] -->|gate: synthetic only| R
  R --> E[Deterministic engine<br/>decides transitions and escalation]
  R --> V[UI renders content verbatim]
  E --> V
  R -. copies of approved passages .-> M[Model adapter<br/>explanations only]
  M -. labelled model text .-> V
  M --- N[["No write path from the model to engine state, content or approval"]]
```

Content lives in the database with provenance; logic lives in code and
declarative pathways; generated text is a separate, labelled output that
cannot write back to either.

## 8. Data flow and trust boundaries

| Boundary | Trusted side | Untrusted input | Control |
|---|---|---|---|
| Settings files | code defaults | `config/*.json` | Allowlisted keys, strict types, size limit, fail closed. |
| Fixture / content import | validator | JSON files | Synthetic declaration and marker, unknown-field rejection, size limit, single transaction. |
| Database file | schema + checks | file on disk | `quick_check`, version check, FK + CHECK constraints, fallback to in-memory rebuild. |
| User text | repository | search box, answers | Tokenised, bound parameters, length/token limits; answers type-checked. |
| Model output (future) | engine, content | generated text | No write path; displayed as model text only; never alters state. |
| Retrieved passages to model (future) | — | passages | Treated as data, not instructions (see SECURITY_AND_FAILURE_MODES). |

## 9. Portable deployment architecture

```text
MenaMedical/                      (application root; may contain spaces)
  run_mena_medical.py             launcher (later: MenaMedical.exe via PyInstaller one-dir)
  run_tests.py
  mena_medical/                   application package (+ db/migrations/*.sql)
  knowledge/                      fixtures + published schema (read-only)
  config/settings.json            shipped defaults; settings.local.json is local-only
  data/                           writable: SQLite database (gitignored; relocatable)
  models/                         optional weights + manifest/checksums/inventory
  runtime/                        optional llama.cpp binaries
  licenses/  docs/  scripts/
```

Development uses the folder-local conda prefix `.env/` (Python 3.12, Tk,
SQLite with FTS5). Conda is a development convenience only, not a runtime
dependency of a packaged build. If the application folder is read-only, the
app runs from an in-memory database (reference mode remains usable).

## 10. Model missing, unavailable or crashing

* Missing file, LFS pointer, wrong format, or AI disabled → unavailable
  adapter, truthful status text, reference unaffected.
* Future runtime adapter: start timeout, health checks, cancellation, per-
  request timeout; any failure moves the adapter to unavailable and the UI
  keeps working because no reference or engine call depends on it.

## 11. Explicit non-goals

* Diagnosis, prescribing, dosing, definitive treatment, invasive or surgical
  procedures, professional-only material.
* Replacing emergency services; claiming an assessment establishes safety.
* Cloud inference, telemetry, accounts, web servers, Electron/Node, Docker,
  mandatory vector databases, PyTorch/CUDA as baseline dependencies.
* LoRA or fine-tuning in the MVP; model-authored rules or content approval.
* Real clinical decision trees or first-aid text in this prototype.
