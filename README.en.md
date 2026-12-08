# Agent Relay

Route a goal into role-owned tasks, record every cross-role handoff, and close with a recomputable coverage number. From 0.4.0 the official route is planned by a configured BYOK model: the app creates a labelled local draft, the model reads the task snapshot and selects one valid owner per task, and the program validates every role/skill choice before committing the route and its run in one transaction.

## What works

- Workbench with job, merged, waiting-for-model and partial totals.
- Role lanes and a handoff chain generated from model-selected owners, with deterministic skill validation.
- Merge results with `task=result` lines; unknown tasks never count as coverage; local drafts cannot be merged.
- Four capabilities: judge, explain, generate, observe. They remain available as clearly non-authoritative local drafts when no model is configured.
- BYOK OpenAI-compatible endpoint: encrypted key at rest, explicit confirmation for every read-only tool step, a bounded four-step loop, task/config/key/message checks inside one transaction, redirect refusal, and a conditional claim token before writing results.
- Model plan, job route and AI run commit in one transaction; a write failure rolls back both.
- Export JSON without API keys, preserving `plan_source` and `authoritative`. Versioned SQLite migration from the 0.1.0 slice to schema 4.
- Chromium evidence at 1280/768/390/360, plus a keyboard plan/merge/export flow and mobile export check.

## Run

```bash
uv sync --locked --extra dev
uv run python -m app.cli serve --port 8080
```

## Boundaries

No real task execution, no real competitor/CRM/message system, no multi-tenant permissions, no background scheduler, no screen-reader or full WCAG audit. Local capabilities are deterministic drafts, not model output. A configured BYOK model is required for the official core route; an explicit manual route is labelled as manual. An already-sent request cannot be forcibly aborted; a late result is rejected by the claim token.

Author: 大钊 · GitHub @wushiyi105-jpg · 17382987315
