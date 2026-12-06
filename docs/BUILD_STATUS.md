# Build Status

- Version: `0.3.0`
- Source base: `4a5b00b` (0.2.0 complete workbench)
- UI: workbench, new job, job detail, AI audit, settings, per-step pending confirmation, run detail
- Schema: 4 (`settings.config_generation`, `records.updated_at`, pending binding/budget columns, multi-step `session_id/step/trace/claim_token/parent_id`)
- Tool loop: `read_job`, `read_observed_output`, `finish`; maximum 4 steps; per-step full-message confirmation
- Authorization: one-snapshot preview with endpoint/model/timeout/output/messages; current job/config generation/key/request checked inside `BEGIN IMMEDIATE`; claim token required for tool advance and final run commit
- Tests: domain, migration, settings encryption, config generation/ABA, atomic claim, stale on job/config/key/request change, expiry, cancellation, concurrent claim, late result, duplicate completion, synthetic step model for four capabilities, injected model port, `finish` before `read_job`, unknown tool, redirect refusal, real HTTP handler
- CI: lint, Python 3.10/3.12 JUnit, wheel outside source tree, Chromium evidence at 1280/768/390/360, keyboard new/merge/export and synthetic two-step confirmation
- Not verified: real model/key, real business systems, multi-tenant permissions, screen reader, full WCAG, background scheduler
