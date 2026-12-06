# Agent Relay

Route a goal into role-owned tasks, record every cross-role handoff, and close with a recomputable coverage number.

## What works

- Workbench with job, merge, partial and AI-run totals.
- Role lanes and a handoff chain generated from declared skills.
- Merge results with `task=result` lines; unknown tasks never count as coverage.
- Four capabilities: judge, explain, generate, observe. Local deterministic rules are the default.
- Optional BYOK OpenAI-compatible endpoint: encrypted key at rest, explicit confirmation for every read-only tool step, a bounded four-step loop, task/config/key/message checks inside one transaction, redirect refusal, and a conditional claim token before writing results.
- Export JSON without API keys. Versioned SQLite migration from the 0.1.0 slice to schema 3.
- Chromium evidence at 1280/768/390/360, plus a keyboard-focus flow and mobile export check.

## Run

```bash
uv sync --locked --extra dev
uv run python -m app.cli serve --port 8080
```

## Boundaries

No real task execution, no real competitor/CRM/message system, no multi-tenant permissions, no background scheduler, no screen-reader or full WCAG audit. Local capabilities are deterministic rules, not model output. An already-sent request cannot be forcibly aborted; a late result is rejected by the claim token.

Author: 大钊 · GitHub @wushiyi105-jpg · 17382987315
