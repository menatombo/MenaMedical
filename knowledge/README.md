# knowledge/

Shipped, read-only knowledge inputs. Nothing in this folder is medical guidance.

| Path | Purpose |
|---|---|
| `fixtures/synthetic_reference_fixtures.json` | Synthetic placeholder entries for the nine navigation topics. Every body starts with `SYNTHETIC TEST FIXTURE — NOT MEDICAL GUIDANCE`. |
| `fixtures/synthetic_assessment_pathways.json` | Two fictional, nonmedical pathways (a pretend robot and a pretend houseplant) used to exercise the assessment engine. Each escalation must declare its `clearance` policy explicitly (required; a missing value rejects the package); the houseplant's `esc_soggy` is `not_auto_clearable`. |
| `fixtures/synthetic_reference_links.json` | Fictional, versioned reference entries and the links from pathway findings (end points and escalations) to them, by stable `reference_id` and `protocol_version`. Every escalation and every substantive end point must be covered; only administrative end points (cancellation, withdrawal, technical failure) may be listed in `coverage_exceptions`. Invalid packages are not loaded (fail closed). Missing-reference handling is tested by simulating drift after a validated load. |
| `schema/assessment-pathway.schema.json` | Published JSON Schema for the pathway authoring format. The authoritative validator is `mena_medical/assessment/definition.py`. |

At startup the application validates these files and imports them into the
writable SQLite database (`<data dir>/mena_medical_dev.sqlite3`, default
`data/`). The fixture importer refuses any file that does not declare itself
synthetic, any record without the marker, and any unknown field.

Clinical content does not exist in this repository. It may only be added
through the process in `docs/CLINICAL_CONTENT_GOVERNANCE.md`, never by
editing these fixtures.
