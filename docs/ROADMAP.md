# Mena Medical — Roadmap

Phases, dependencies, completion criteria, tests and release gates. No phase
depends on external funding being secured; none is assumed. Dates are not
committed. "Done" means the completion criteria were met with recorded test
evidence.

```mermaid
flowchart LR
  P1[1 Nonclinical engineering prototype] --> P2[2 Functional offline reference app]
  P1 --> P3[3 Deterministic assessment engine]
  P2 --> P4[4 Local inference integration]
  P3 --> P4
  P5[5 Clinical content development and independent review] --> G{Release gates}
  P2 --> P6[6 Hardware compatibility and accessibility validation]
  P3 --> P6
  P4 --> P6
  P6 --> G
  G --> P7[7 Public release readiness]
```

## Phase 1 — Nonclinical engineering prototype (current)

* Depends on: approved project scope.
* Deliverables: docs set, package skeleton, SQLite schema v1–v2 and
  migrations, synthetic fixtures, repository + FTS5/fallback search, Tkinter
  home/topic/search views, engine foundation, unavailable inference adapter,
  unittest suite, GUI smoke test.
* Completion criteria: app launches with no model/network; every screen shows
  the development warning; all prototype content is synthetic; tests pass on
  Windows; test results recorded.
* Testing: unit tests for every module; GUI smoke test.
* Status: implemented 2026-11-30.

## Phase 2 — Functional offline reference application

* Depends on: phase 1.
* Deliverables: content release model (immutable snapshots, release pinning,
  activation in one transaction), read-only runtime access to the content
  database separated from writable user/incident state, misspelling and
  synonym handling, printable reference views (optional), accessibility pass
  (focus order, scalable text verified, screen reader labels), PyInstaller
  one-directory packaging prototype with Tcl/Tk verified.
* Completion criteria: packaged build runs on a clean Windows machine with
  networking disabled, from a path with spaces and non-ASCII characters, and
  from a read-only folder; search quality measured on a synthetic query set.
* Testing: packaging reproducibility, clean-machine run, read-only folder,
  corrupt/missing DB, misspelling/short/ambiguous query tests.

## Phase 3 — Deterministic assessment engine

* Depends on: phase 1 (foundation exists).
* Deliverables: UI wiring (question screen, persistent escalation/emergency
  controls that never wait on inference, unknown/not-sure options, skip to
  reference), reassessment and audited correction UI, explicit user-controlled
  export of session state, conflict/priority rules defined by clinical
  reviewers, additional validator checks requested by reviewers.
* Completion criteria: all transitions covered by synthetic tests; malicious
  definitions rejected; no UI path clears an escalation silently.
* Testing: property-style tests over synthetic pathways, serialisation
  round-trips, UI smoke tests for each state.
* Status: engine hardening (three-valued logic, state validation, content
  withdrawal rules) and synthetic UI wiring implemented 2026-11-30 (question
  screen, unknown options, persistent escalation banner, reassessment, reset,
  blocked-content view). Audited correction workflow and UI, and offline
  reference navigation from findings by stable id, added 2026-11-30. Four
  distinct escalation operations (correction, resolution, acknowledgment,
  dismissal) with per-condition clearance policies, structured operator
  identity and reason codes, load-time reference coverage validation, and
  opt-in session persistence (`docs/SESSION_PERSISTENCE.md`) added
  2026-11-30. Approved 7-day / 30-day retention, a startup consent prompt
  (decline by default, per run), mandatory explicit clearance rules, a
  scrollable keyboard-reachable content area and a broader QA pass
  (`docs/QA_REPORT.md`) added 2026-11-30. Remaining: a protecting codec or full-database encryption
  (needs approval), user-controlled export, reviewer-defined rules and
  clinically validated clearance policies.

## Phase 4 — Local inference integration

* Depends on: phases 2–3; model + runtime already present locally (gpt-oss-20b
  MXFP4, llama.cpp b12774).
* Deliverables: `LlamaServerAdapter` (argument arrays, 127.0.0.1, `--offline`,
  startup timeout, health check, cancellation, bounded context, clean
  shutdown, crash recovery), Harmony-format handling, grounded explanation of
  approved passages with citation verification, model preparation command
  (checksums, resumable, atomic, license notices; never triggered offline).
* Completion criteria: reference and engine unaffected by absent, slow,
  crashed or cancelled inference; model output always labelled; no write path
  to state or content.
* Testing: fake-server tests for timeouts/crashes, prompt-injection and fake
  citation tests, unsafe-output evaluation (qualified review), resource limits.

## Phase 5 — Clinical content development and independent review (parallel)

* Depends on: governance process (`CLINICAL_CONTENT_GOVERNANCE.md`), qualified
  reviewers, source licences confirmed.
* Deliverables: source inventory (not a scraped corpus), licence review,
  authored drafts with provenance, independent clinical review of every
  active pathway/protocol, clinical test cases with reviewed expected
  outcomes, regulatory/labelling assessment.
* Completion criteria: approvals recorded per revision; no unreviewed item in
  a candidate release.
* Note: this phase gates any emergency-use release. Engineering does not
  invent thresholds, interventions or age definitions.

## Phase 6 — Hardware compatibility and accessibility validation

* Depends on: phases 2–4.
* Deliverables: measurements on representative low-end laptops (≤4 GB RAM)
  and a mid-range 16 GB laptop (OS, CPU, RAM, storage, model hash, context, peak memory, startup, time to
  first token, tokens/s, reference latency under inference), low-memory
  fail-closed behaviour, accessibility and time-pressure usability tests.
* Completion criteria: published hardware matrix with measured values only.

## Phase 7 — Public release readiness

* Depends on: all release gates.
* Deliverables: reproducible portable build, licences/notices, security
  reporting policy, contribution and clinical review policies, release
  checklist, signed or otherwise authenticated content releases.

## Release gates

| Gate | Required evidence |
|---|---|
| G1 Engineering | Full automated suite passing on target OS; clean-machine offline run. |
| G2 Content | Every active item approved by qualified independent reviewers; provenance complete; no synthetic content in a clinical release. |
| G3 Safety | Critical omission / false reassurance evaluation reviewed; escalation tests pass. |
| G4 Regulatory & labelling | Applicable medical software obligations assessed before distribution. |
| G5 Hardware & accessibility | Measured hardware matrix; accessibility test results. |
| G6 Licensing | Code, runtime, model and content licences reviewed; no weights bundled without redistribution review. |
| G7 Maintainer authorisation | Project maintainers approve publication. |

No emergency-use release occurs until G1–G7 pass. Development builds remain
labelled nonclinical and not for emergency use.
