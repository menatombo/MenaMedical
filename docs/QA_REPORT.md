# QA report for independent review

Scope: the Mena Medical **development prototype** (synthetic, fictional test
content only). Nothing here is medical guidance, and this report makes no
claim of clinical readiness. Real patient data and real clinical protocols
were not used anywhere.

Date of this pass: 2026-11-30. Interpreter used for the Windows runs: the
project-local Python 3.12 environment, invoked with `-B` (no bytecode files).
All checks ran offline.

## 1. How to reproduce

From the project root (PowerShell):

```powershell
.\.env\python.exe -B run_tests.py                     # full automated suite
.\.env\python.exe -B run_mena_medical.py --smoke-test # off-screen GUI smoke test
.\.env\python.exe -B run_mena_medical.py --status     # startup status, no window
.\.env\python.exe -B scripts\publication_audit.py     # public-file audit (--write regenerates the manifest)
.\.env\python.exe -B scripts\public_set_check.py      # suite run from a temp copy of the public files only
```

## 2. Results (Windows development machine)

| Check | Result |
|---|---|
| Full suite (`run_tests.py`) | 390 tests, OK, 0 skipped (about 36 s) |
| Clean public set (`public_set_check.py`) | 98 public files copied, 0 private files in the copy; 390 tests, OK, 2 skipped (listed below) |
| GUI smoke test (`--smoke-test`) | PASS; no consent prompt shown (headless), no session saving active |
| Startup status (`--status`) | exit 0; reference ready (synthetic content), session persistence off, optional AI assistant unavailable |
| Publication audit | 98 public files, 0 with findings, 0 private paths in the public set |
| Session store created by these runs | none (persistence is off in the shipped configuration and headless runs never save) |

Tests skipped in the clean public-set run, by design, because they check the
private working-copy exclusion rules that a public copy does not contain:

* `test_publication_privacy.RealRepositoryTests.test_private_names_not_in_public_gitignore`
* `test_publication_privacy.RealRepositoryTests.test_private_originals_excluded_by_combined_rules`

No other test depends on private files.

Test count: 330 before this pass, 390 after (60 net new: 24 startup consent
and retention, 8 engine properties, 14 store fuzzing / concurrency /
migration, 6 keyboard and warning walkthroughs, 3 offline guard, 3 clearance,
2 session store hardening).

## 3. What this pass added

| Area | What is tested | Where |
|---|---|---|
| Engine determinism | 120 fixed seeds × 30 random operations (answers incl. unknown and invalid values, reassessment, corrections with every reason code, retractions, acknowledgment, resolution, dismissal, invalid calls, resets), each script run twice on fresh engines; states and evaluations must match (ignoring random session ids and clock times). `evaluate()` must not change state. | `tests/test_qa_engine_properties.py` |
| Escalation invariant | After every random step: an active escalation disappears only through `escalation_cleared_by_correction` (erroneous-input reason, `auto_on_correction`, condition refers to the corrected question and is definitely FALSE), `escalation_resolved` (`auto_on_correction`, FALSE) or `escalation_dismissed` (protocol-defined dismissal), recorded in the same step. Acknowledgment, reassessment and answers never remove one; an escalation whose condition is not definitely FALSE stays; `not_auto_clearable` conditions are never removed; the audit history only grows; rejected calls never mutate their input. | same |
| Restore round trips | Every intermediate random state survives `to_dict` → JSON → `restore()`. A hand-built set of states covers **every** audit event type (all 14) and each round-trips through JSON/restore and through the session store. | same |
| Session store fuzzing | Seeded byte flips (150 cases), whole-page damage, 30+ truncation points, appended garbage, empty and header-only files. Every case must end in a refused store, a non-OK load, or a load identical to the original state; a refused store must be byte-for-byte untouched; no other exception may escape. | `tests/test_qa_session_store.py` |
| Concurrency | Two store instances on one file; a stale or divergent writer cannot rewrite history; lock contention fails cleanly then succeeds; three threads (each its own app instance) saving concurrently; two **processes** creating and writing one store at the same moment; two app instances with consent plus a third starting up. | same |
| Migration idempotency | Knowledge DB from an empty file, re-run migration (no change, identical schema), reopen, fixture reload skipped when unchanged and identical when forced; app startup twice on one data folder; session store creation re-run three times without change; zero-byte store refused, not overwritten; in-memory and on-disk schemas identical. | same |
| Startup consent | Prompt only for the interactive app and only when the config allows persistence; decline is the initial focus, first in Tab order, and the result of Enter, Escape and window close; accept via Tab + Space; decision recorded once, as a lifecycle note without personal data; consent applies to one run only; store failure stays memory-only; notes follow retention and "delete all"; `--status` and `--smoke-test` never prompt or save. | `tests/test_startup_consent.py` |
| Approved retention | 7-day default and 30-day maximum recorded in config; 1, 7, 29, 30 accepted; 0, negatives, 31+, huge values, decimals, text, booleans, lists, objects, infinity and NaN rejected with a notice and replaced by 7; a local override above 30 is rejected. | same |
| Explicit clearance | A condition without `clearance` rejects the definition (synthetic or not) and the whole knowledge package; the app then switches assessments off; every shipped fictional condition declares it. | `tests/test_escalation_operations.py` |
| Keyboard-only walkthroughs | With the window mapped off-screen and real key events: consent dialog; home, topic, search; picker, choice and integer questions, escalated step, acknowledgment, correction menu and form, reassessment menu and form, linked reference, reset; saved sessions, delete confirmation (Cancel focused), read-only view; withdrawn (blocked) and ended views; missing reference. On each screen a widget has focus and every placed interactive widget is reachable with Tab. | `tests/test_qa_ui_keyboard.py` |
| Warnings on every screen and dialog | The development banner on every screen; the synthetic-content strip on every content screen and in the consent dialog; the fictional-pathway notice on every assessment screen; no reassuring wording. | same, plus existing UI tests |
| Offline guard | Startup, assessment, corrections, references, search, consent, session save/load/delete, consent dialog and the GUI smoke test run with every socket entry point replaced by a refusing stub; `--status` and `--smoke-test` run in a subprocess with the same guard. No network call may be attempted. | `tests/test_qa_offline.py` |
| Publication audit | Rerun over the public file set; manifest regenerated. | `scripts/publication_audit.py`, `docs/PUBLICATION_MANIFEST.md` |
| Clean public set | The suite is run from a temporary copy containing only the public files. | `scripts/public_set_check.py` |

## 4. Defects found and fixed by this pass

1. **Engine (found by the randomized pass).** After a retraction moved the
   position back, answering the question again advanced one step only, while
   other answers recorded earlier still applied further on. The result was a
   state that the engine's own `restore()` rejected, so the session could not
   be saved or resumed. Fixed: the position after an answer is always the
   replay of all recorded answers (the same rule `restore()` checks). A
   targeted regression test reproduces the original case.
2. **Session store, damaged text.** Some byte flips produced text that could
   not be decoded, and the decoding error escaped instead of being reported
   as damage. Fixed: undecodable data counts as a damaged store.
3. **Session store, damaged schema.** A flipped byte in the stored schema
   could rename a column and pass SQLite's quick check, leading to an
   unexpected error when listing sessions. Fixed: the store opens only if its
   tables and safeguard triggers match this format exactly; otherwise it is
   refused and left untouched. This also refuses a store whose append-only
   triggers were removed.
4. **Session store, unverified summary columns.** The listing columns (for
   example the escalated flag) were not covered by the hash chain, so damage
   there could misreport a session. Fixed: on load they must agree with the
   verified snapshot, otherwise the session is reported as corrupt; damaged or
   implausible expiry dates are treated as expired, so damage can never extend
   retention.
5. **Session store, concurrent creation.** Two instances creating the store
   at the same moment could see a half-created file and refuse it. Fixed: the
   store is built in a temporary file and moved into place only if none
   exists (never overwriting).
6. **Keyboard reachability.** With an escalation banner shown, the bottom of
   the correction form (remaining reason codes, Record and Cancel) was cut off
   at the default window size, and Tab skipped the hidden controls. Fixed: the
   content area scrolls and the focused control is scrolled into view; the
   reason codes use a compact grid.

## 5. Behaviour changes a reviewer should know about

* Session saving is turned on only by the startup consent prompt; the
  in-session opt-in screen was removed.
* `clearance` is now required for every condition; there is no default.
* Session store format is now 2 (adds lifecycle notes). Format-1 stores from
  earlier development runs are reported as incompatible and left untouched.
* Stricter store checks can report as damaged a store that earlier builds
  would have opened (for example one whose triggers were removed).

## 6. Known limits

* GUI tests drive Tk widgets and real key events in an off-screen window;
  they do not test screen readers, contrast or visual layout on real
  displays. The manual check in `LOCAL_SETUP.md` §7 covers what automation
  cannot judge.
* The randomized tests are seeded and bounded (reproducible, not exhaustive);
  they use the two fictional pathways plus a small truth-table pathway.
* Fuzzing targets the session store file only, with a fixed seed; it is not
  coverage-guided.
* Concurrency tests use threads and two local processes on one machine; they
  do not cover network file systems or sync folders (which are unsupported).
* The offline guard replaces Python's socket entry points; it does not
  monitor traffic at the operating-system level.
* Saved sessions are not encrypted (synthetic data only); deletion is logical,
  not guaranteed physical erasure; the audit trail records an unauthenticated
  local operator and does not verify identity.
* The clearance values in the fictional fixtures are engineering test choices.
  Real protocols need clinically validated clearance and dismissal policies.
* The clean public-set run proves the public files run without private files
  on this machine; it does not replace inspection of tracked files and
  repository history before publication.
