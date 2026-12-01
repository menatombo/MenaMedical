# Mena Medical — Security and Failure Modes

Scope: the engineering prototype as implemented on 2026-11-30 (rows 20-24 added on 2026-11-30), plus design
rules for later phases. "Tested" cites automated tests in `tests/`.

| # | Area | Risk | Current behaviour / control | Evidence |
|---|---|---|---|---|
| 1 | Local data privacy | Sensitive incident data persisted or leaked | No incident data is stored. Assessment state is in memory; export is a future explicit user action. No logs are written by the app. The only file written is the synthetic dev database in the data folder. | Design; `services.py` |
| 2 | Telemetry / accounts | Tracking, lock-in | None. No network code exists in the package. | Source search 2026-11-30: no `socket`, `urllib`, `http`, `subprocess`, `eval`, `exec` or `os.system` in `mena_medical/` |
| 3 | External runtime services | Dependency on a remote service | None required. Optional llama.cpp is a local process (future), 127.0.0.1 only. | `test_starts_without_model_runtime_or_network` |
| 4 | Database corruption | Crash or wrong content | `quick_check` on open; damaged/non-database files → in-memory rebuild from fixtures with a visible notice; the damaged file is kept for inspection. | `test_corrupted_database_falls_back_to_memory_and_keeps_file`, `test_garbage_file_raises_knowledge_store_error` |
| 5 | Schema mismatch | Newer DB modified by older app | Refused untouched (`SchemaVersionError`); version markers must agree; failed migrations roll back. | `test_newer_schema_is_refused_without_modification`, `test_failed_migration_rolls_back` |
| 6 | Unavailable resources | Missing fixtures, migrations, config, unwritable data dir | Missing config → defaults; unwritable/blocked data dir → in-memory DB; missing/corrupt fixtures → app starts, says reference unavailable, tiles remain. | `test_missing_fixtures_degrade_without_crashing`, `test_data_dir_is_a_file_falls_back_to_memory`, `test_ui_survives_missing_reference_content` |
| 7 | Missing or incompatible model files | Crash, false "AI ready" | Header-only inspection: missing, LFS pointer, non-GGUF, truncated → unavailable with reason. This build is always unavailable. | `tests/test_inference.py` |
| 8 | Model crashes, inference timeouts | UI hang, lost reference access | Future adapter: start timeout, health checks, request timeout, cancellation; failures → unavailable. Reference/engine never call the adapter. | Design (phase 4) |
| 9 | Insufficient RAM / storage | Swapping makes the app unusable | Prototype needs only Python+Tk+SQLite. Future: refuse model start below a measured RAM threshold; fail closed into reference mode; no hard support claims before measurement. | Design (phase 6) |
| 10 | Prompt injection, untrusted retrieved content | Model follows text in passages or user input | Future: passages and user text passed as data in delimited fields; model output cannot change state or content; critical actions rendered from DB, not model text; citations verified; not relying on a safety prompt alone. | Design (phase 4) |
| 11 | Malformed inputs | Injection, crashes | Search: `[^\W_]+` tokenisation (same rules for FTS5 and fallback), 200-char/8-token limits, bound params, FTS operators neutralised, LIKE wildcards escaped. Answers: strict type checks (bool ≠ int). Settings: allowlist + strict types + 64 KiB cap. Fixtures: 2 MiB cap, unknown fields rejected, every id/value type-checked before use as a key or set member (malformed values → `FixtureError` / `PathwayDefinitionError`, never `TypeError`). | `test_search_*`, `test_answer_validation`, `SettingsTests`, `tests/test_parser_fuzz.py`, `tests/test_search_parity.py` |
| 12 | Invalid assessment transitions | Skipped questions, silent de-escalation | Only the current question can be answered; terminal states reject answers; escalations sticky; clearing needs reason + actor and a resolved condition; every change is in the audit log. | `CriticalStateTests`, `test_invalid_transitions_rejected` |
| 13 | Malicious pathway definitions | Code execution | No eval/exec; 11 allowlisted operators via a dispatch table; depth limit 8; 500-node cap; cycles rejected. | `test_operator_allowlist_is_closed`, `test_code_like_strings_are_inert_data` |
| 14 | Dependency integrity | Tampered runtime/model | Stdlib only for the app. Model SHA-256 recorded (`models/SHA256SUMS.txt`) and re-verified 2026-11-30; llama.cpp zip hashes recorded in `LOCAL_SETUP.md`. Future: verify hashes before launch; signed content releases. | `models/MODEL_INVENTORY.md` |
| 15 | Safe error reporting | Leaking internals or user text | User-facing messages come from `MenaMedicalError` subclasses with fixed text; no stack traces, SQL or user input shown. Status shows only an exception class name when content fails to load. | `errors.py`, `services.py` |
| 16 | Graceful degradation | Total failure | Order: file DB → in-memory DB → reference unavailable but app usable for navigation; AI independent. Deterministic engine does not need AI. | Services tests |
| 17 | Accidental activation of unvalidated clinical content | Unreviewed guidance shown | Build flag False; gate requires exact channel, release id and boolean acknowledgement; env vars ignored; unknown/malformed values → synthetic; repository binds class + approved + non-withdrawn + pinned release; schema forbids approved synthetic rows. | `ContentGateTests`, `GatingTests`, `test_clinical_request_in_settings_stays_synthetic_with_warning` |
| 18 | Read-only install folder | Crash on write | Data dir relocatable (`--data-dir`, `MENA_MEDICAL_DATA_DIR`, settings); write failure → in-memory DB. | `test_data_dir_is_a_file_falls_back_to_memory` |
| 19 | LAN exposure of inference server | Remote access | Start script always binds 127.0.0.1 and passes `--offline`; future adapter keeps this and validates executable/model paths. | `scripts/start-llama-server.ps1` |
| 20 | Missing or unknown answers in branching | Missing data selects a less-cautious branch | Kleene three-valued predicates; `not`/`neq` of UNKNOWN is UNKNOWN; only TRUE transitions are taken, so UNKNOWN follows the default branch and is recorded (`transition_unresolved`, missing information); every escalation declares `on_unknown` (`escalate`/`flag`); clearing requires FALSE. | `tests/test_truth_logic.py` |
| 21 | Tampered or corrupted saved state | De-escalation, skipped steps, crash | `from_dict` structural validation + `restore` semantic validation against the pathway and audit log; rejection is total (`StateValidationError`). | `tests/test_state_validation.py` (incl. >1,000 fuzzed mutations and random documents) |
| 22 | Withdrawn or superseded content in use | Session continues on withdrawn guidance | Status checked on every operation (fail closed); progression blocked; escalations preserved and shown; restart on current release or end session; withdrawal irreversible by trigger. Rules: CLINICAL_CONTENT_GOVERNANCE §5a. | `tests/test_content_lifecycle.py` |
| 23 | Migration parsing | Statement split inside a literal or trigger corrupts schema | `sqlite3.complete_statement()` boundaries; incomplete trailing statement refused; one transaction per migration. | `tests/test_migration_splitter.py` |
| 24 | Assessment UI bypassing the engine | UI advances, hides or clears escalations itself; AI influences steps | The assessment screens hold only states returned by engine calls and render only `evaluate()` output; no clear-escalation control; invalid input leaves state unchanged; only gated, current synthetic pathways can start; the module does not use the inference adapter. | `tests/test_ui_assessment.py` (static no-mutation check, engine spy, inference stub) |
| 25 | Corrections used to dismiss escalations | A corrected (or unknown, missing, withdrawn) answer silently removes an escalation that another condition still requires; a failed re-evaluation leaves a half-applied state | Corrections go through `request_correction`. Original events are immutable and the correction is a separate audited event. Only the engine may resolve, and only an escalation whose condition refers to the corrected question and is definitely FALSE. TRUE or UNKNOWN keeps it, so other active conditions keep the session escalated. Withdrawn content blocks the correction. Any re-evaluation error records only `correction_failed`, with the state unchanged. Result is post-validated by `restore()`. The UI cannot clear escalations. | `tests/test_correction_workflow.py`, `tests/test_ui_correction_references.py`, `tests/test_acceptance.py` |
| 26 | Wrong or fabricated reference shown for a finding | Display-string lookup picks the wrong entry; missing entries silently replaced | Links use stable ids and protocol versions, inside the content gate, offline. Missing, incompatible, withdrawn and unlinked references are explicit messages with no text. No generation or substitution. | `tests/test_reference_links.py`, `tests/test_ui_correction_references.py` |
| 27 | Publishing private material | Private documents, personal identifiers or local paths published | Private names are excluded through the local exclude file, not the public ignore file. `scripts/publication_audit.py` lists the public set using the combined ignore rules and scans it. The publisher still has to inspect tracked files, staged content and history. | `tests/test_publication_privacy.py`, `docs/PUBLICATION_MANIFEST.md` |

## Residual risks and open items

* The read-only *application* folder case is covered via a blocked data
  directory; a real read-only install (ACL-protected folder) has not been
  tested yet.
* No packaging has been done; Tcl/Tk inclusion and clean-machine behaviour
  are untested.
* GUI tests verify construction and navigation, not visual accessibility
  (contrast, screen readers); a manual procedure is in `LOCAL_SETUP.md` §7.
* Security reporting contact and policy are not yet defined (README says to
  report privately).
* Assessment sessions are not saved yet. Persistence (storage, retention,
  local protection) is only proposed in `SESSION_PERSISTENCE_PROPOSAL.md`
  and awaits approval.
* Engine-side resolution of escalations after a correction is the default
  policy; whether it should be allowed at all (versus requiring an attributed
  `clear_escalation`) is a decision that clinical reviewers still need to
  make.
