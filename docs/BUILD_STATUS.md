# Build Status

- Version: `0.3.0`
- Source base: `4a5b00b` (0.2.0 complete workbench)
- UI: workbench, new job, job detail, AI audit, settings, per-step pending confirmation, run detail
- Schema: 3 (`records.updated_at`, pending binding/budget columns, multi-step `session_id/step/trace/claim_token/parent_id`)
- Tool loop: `read_job`, `read_observed_output`, `finish`; maximum 4 steps; per-step full-message confirmation
- Authorization: current job/config/key/message checked inside `BEGIN IMMEDIATE`; claim token required for tool advance and final run commit
- Tests: domain, migration, settings encryption, atomic claim, stale on job/config/key change, expiry, cancellation, concurrent claim, late result, duplicate completion, synthetic step model for four capabilities, `finish` before `read_job`, unknown tool, redirect refusal, real HTTP handler
- CI: lint, Python 3.10/3.12 JUnit, wheel outside source tree, Chromium evidence at 1280/768/390/360 and keyboard focus/mobile export
- Not verified: real model/key, real business systems, multi-tenant permissions, screen reader, full WCAG, background scheduler
