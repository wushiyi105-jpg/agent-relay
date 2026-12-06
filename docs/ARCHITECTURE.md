# Architecture

```text
browser
  -> app.server (ThreadingHTTPServer, HTML + JSON)
     -> app.domain (routing, handoffs, checks, local capabilities)
     -> app.ai (preview / confirm orchestration)
        -> app.store -> SQLite (records, ai_runs, ai_pending, settings)
        -> app.model -> OpenAI-compatible endpoint (only after confirmation)
        -> app.security -> AES-GCM key file
```

## Invariants

- Routing is deterministic and derived only from declared roles, skills and tasks.
- A conflict is not silently resolved: the first candidate is shown, but the job remains `partial` and `checks` marks it `block`.
- Merge only accepts known task names; unknown names stay outside coverage.
- Local observe recomputes coverage from known tasks; remote model notes are appended but cannot rewrite `merged`, `missing`, `unknown` or `authoritative`.
- BYOK preview never sends. Confirm compares job, config and message digests inside `BEGIN IMMEDIATE`, then marks `attempted_at` for the UTC day budget.
- API keys are encrypted at rest and never rendered or exported.

## Persistence

Schema 2 adds `records.updated_at` and pending snapshot columns (`job_digest`, `config_digest`, `send_digest`, `job_snapshot`, `config_snapshot`, `attempted_at`) while preserving the 0.1.0 `records` table.
