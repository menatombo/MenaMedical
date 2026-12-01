# Mena Medical — Clinical Content Governance

Status: process definition for future content. **No clinical content exists in
this repository.** The prototype contains only synthetic fixtures, and the
build cannot enable clinical content (`CLINICAL_CONTENT_SUPPORTED = False`).

Core rule: **no generated content — from a language model, a script, or any
automated process — may ever become approved medical guidance
automatically.** Approval is a recorded human decision by a qualified
independent reviewer, per item, per revision.

## 1. Source provenance

* Maintain a source inventory, not a scraped corpus. Candidate publishers
  named in the project plan (e.g. AHA, Red Cross, WHO, CDC, FEMA as applicable) must
  each be checked for current version, jurisdiction, licence and
  redistribution terms. Public accessibility does not establish permission.
* Each `sources` row records: title, publisher, URL, source revision/edition,
  section locator, jurisdiction, language, licence, retrieval date, notes.
* Every reference record, protocol step and assessment rule must link to a
  source and section. Unlinked items cannot be approved (schema CHECK:
  approved records require `source_id`).
* No fabricated citations, approvals or reviewer identities, including in
  tests (test reviewers must be marked synthetic).

## 2. Content versioning

* Records carry a stable `record_id` and a monotonically increasing
  `current_revision`; every revision is stored in `content_revisions` with a
  change note. Pathways are versioned by `(pathway_id, version)` with a
  SHA-256 of the canonical definition.
* Releases (`content_releases`) are immutable snapshots with a content
  version. The application pins exactly one release; activation is a single
  transaction (no partial activation).
* Reviews attach to a specific revision. Any edit creates a new revision that
  requires fresh review.

## 3. Qualified medical reviewer requirements

* Reviewers must hold a current qualification relevant to the content (e.g.
  emergency medicine, paramedicine, emergency nursing, recognised first-aid
  instructor-trainer for lay content) in the stated jurisdiction.
* Recorded per reviewer: name, qualification, registration/licence identifier
  where applicable, jurisdiction, declared conflicts of interest, date added.
* Independence: the author of an item cannot be its approving reviewer.
  Age-specific pathways (adult/child/infant), escalation logic,
  contraindications and handoff guidance require reviewers with matching
  competence. High-risk items require two independent approvals (proposed;
  final rule to be set by the clinical lead).

## 4. Review and approval states

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> in_review: submitted with provenance
  in_review --> draft: changes requested
  in_review --> reviewed: reviewer sign-off recorded
  reviewed --> approved: required approvals complete + release assembly
  in_review --> rejected
  approved --> withdrawn: safety issue, outdated, licence problem
  reviewed --> withdrawn
  withdrawn --> [*]
  rejected --> [*]
```

* States are stored in `review_status`; decisions in `clinical_reviews`.
* Synthetic rows can never be `approved` (schema CHECK).
* Only `approved`, non-withdrawn rows in the pinned release are readable
  through a clinical gate; all other states are invisible to the UI.

## 5. Withdrawal and correction

* Withdrawal sets `review_status = 'withdrawn'` and `is_withdrawn = 1`
  (constraint keeps them consistent) and records reason, actor, time and any
  replacement in `content_withdrawals`.
* Corrections are new revisions with fresh review; the withdrawn revision
  remains in history for audit.
* Urgent safety withdrawals are published as a new release; the offline update
  process must allow distributing a withdrawal-only release quickly.

## 5a. Withdrawal, release replacement and active sessions

Rules implemented by `ContentRepository.pathway_status`, the engine and
migration `0003_withdrawal_safeguards.sql`:

1. **Withdrawal is one-way.** `withdraw_pathway(conn, id, version, reason,
   actor)` sets the withdrawn flag/status and writes `pathway_withdrawals`
   (reason, actor, UTC time). Database triggers abort any attempt to
   un-withdraw a pathway version or reference record; a corrected item must be
   published as a new version/revision with fresh review.
2. **Statuses.** For a (pathway, version) in the active content class:
   `withdrawn` if withdrawn (regardless of release); `superseded` if not part
   of the active release (pinned clinical release, or the newest synthetic
   release); `active` otherwise; `missing` if absent. The current version is
   the non-withdrawn version of the same pathway in the active release.
3. **New sessions** can start only on `active` versions; withdrawn versions
   are never offered.
4. **Detection.** Status is re-checked on every engine operation, not cached;
   a non-active result also evicts the definition from the engine cache.
   Release tooling must still call `AssessmentEngine.invalidate()` after a
   release change or re-import. A status lookup failure is treated as not
   active (fail closed).
5. **Active sessions on non-current content** (detected at the next
   submit/evaluate): further progression is blocked
   (`PathwayNotCurrentError`); the evaluation shows a notice instead of the
   step content; active escalation flags and reasons are preserved and still
   shown; the only allowed action is:
   * `restart_on_current_release` (superseded, replacement exists): a new
     session on the current version; the audit log records
     `restarted_from` with the previous session, version, active escalations
     and their reasons, and the new evaluation lists them in
     `prior_session_escalations`. Answers are **not** carried over — they must
     be re-asked under the reviewed current content.
   * `end_session` (withdrawn, or no replacement): the user is directed to
     reference content and qualified help.
6. Saved sessions referring to a version that no longer exists in the store
   fail `restore` validation and are not resumed.
7. Clinical reviewers decide each escalation's `on_unknown` behaviour
   (`escalate` or `flag`) as part of pathway review.

## 6. Clinical validation requirements

* Clinical test cases and expected outcomes are written and approved by
  qualified reviewers, not engineers.
* Evaluation measures critical omissions and false reassurance, not answer
  similarity. A finite test suite does not prove medical safety.
* Usability under time pressure and accessibility testing are required before
  release.

## 7. Separation of synthetic fixtures from clinical guidance

* Fixtures live only in `knowledge/fixtures/`, must declare
  `content_class: "synthetic"`, `is_synthetic: true`, carry the marker
  `SYNTHETIC TEST FIXTURE — NOT MEDICAL GUIDANCE` in every body and the
  `[SYNTHETIC]` title prefix, and describe fictional nonmedical scenarios.
* The importer refuses fixtures that do not meet these rules; the database
  enforces class/flag agreement; the repository binds the gate class into
  every query, so the two classes cannot appear together.
* Synthetic mode always shows the development warning on every screen.

## 8. Release restrictions for unvalidated content

* No unreviewed clinical content in any emergency-use release.
* Development builds are unmistakably labelled nonclinical and not for
  emergency use. Disclaimers alone are insufficient; regulatory obligations
  must be assessed before public distribution.
* Clinical support may only be switched on in code
  (`CLINICAL_CONTENT_SUPPORTED`) after gates G2–G4 in `ROADMAP.md` pass, and
  even then requires an explicit channel, a pinned release id and an explicit
  boolean acknowledgement in settings.

## 9. Conflicting, outdated or uncertain guidance

* Conflicts between sources are escalated to the clinical lead; resolution and
  rationale are recorded with the item. Engineering does not choose between
  clinical sources.
* Every source has a review-by date; outdated sources trigger re-review or
  withdrawal.
* Where evidence is uncertain or missing, the application states the
  limitation and directs the user to qualified help; it never fills gaps with
  generated text.

## 10. Required independent review before public clinical use

Before any public clinical use: independent review of every active workflow
and protocol (including age-specific pathways, contraindications, escalation,
uncertainty and handoff), recorded approvals per revision, a completed
regulatory and labelling assessment, and maintainer authorisation. Until then the
project ships only nonclinical builds.
