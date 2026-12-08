# Changelog

## 0.4.0

- Make model planning the official core path: create saves a labelled local draft, BYOK model reads `task_specs`/roles, selects one owner per assignable task, and the program rejects omissions, unknown/repeated tasks, non-candidate owners and tasks with no eligible role.
- Add `plan_source=model|manual|local-draft`, `authoritative`, resolved candidate lists, recomputed handoffs and a blocking plan check; local drafts cannot merge.
- Commit the job route, `ai_runs` row and pending terminal state in one transaction; a write failure rolls back all three, and a late job/config change is rejected by the existing claim token and digest.
- Add explicit manual-route POST with a visible non-model label; auto-create starts a `plan` pending only when BYOK is configured.
- Default mode becomes BYOK; no configured model means the core route stays an explicit draft instead of quietly completing with local rules.
- Add five plan tests: valid owner selection, invalid plan families, two model variants, no-model rejection, and write-interruption rollback/retry.
- Update workbench, job detail, audit/run labels, export provenance, version footer, UI evidence and README/docs to 0.4.0.

## 0.3.0

- Replace the one-shot tool payload with a bounded 4-step loop: the model chooses `read_job`, `read_observed_output` or `finish`.
- Require a separate full-message confirmation for every model step; reject unknown tools, arguments and `finish` before `read_job`.
- Check current job, settings, key fingerprint and stored messages inside `BEGIN IMMEDIATE` before issuing a claim token.
- Add conditional tool-step advance and atomic run/terminal commit; late, duplicate or cancelled results cannot overwrite a newer state.
- Add schema 3 migration for `session_id`, `step`, `trace`, `claim_token` and `parent_id`.
- Add schema 4 monotonic `config_generation`, one-snapshot preview construction, full request-target binding, explicit ports/`AIService` boundary, and keyboard form/confirm/merge/export evidence.
- Add 768px, keyboard-focus and mobile-export UI evidence.

## 0.2.0

- Add dedicated workbench, new job, detail, audit, settings, pending confirmation and run detail pages.
- Add role lanes, handoff chain, routing checks, merge coverage and unknown-result isolation.
- Add judge, explain, generate and observe capabilities with deterministic local baselines.
- Add optional BYOK OpenAI-compatible endpoint with AES-GCM key storage, full message preview, three digests, one-request confirmation and UTC daily budget.
- Add schema 2 migration preserving the 0.1.0 `records` table.
- Add JUnit, wheel and Chromium UI evidence CI.

## 0.1.0

- Initial runnable slice: parse roles/tasks, route by skill, compute handoffs and merge coverage.
