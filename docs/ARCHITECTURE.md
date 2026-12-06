# Architecture

```text
browser
  -> app.server (ThreadingHTTPServer, HTML + JSON)
     -> app.ai.AIService (use-case boundary)
        -> app.ports.StorePort -> app.adapters.SqliteStoreAdapter -> app.store -> SQLite
        -> app.ports.ModelPort -> app.adapters.HttpModelAdapter -> app.model -> endpoint
        -> app.domain (routing, handoffs, checks, local capabilities)
        -> app.security -> AES-GCM key file
```

## Ports and adapters

- **HTTP adapter**: `app.server.Handler` over stdlib `ThreadingHTTPServer`; it only parses HTTP and renders pages.
- **Application service**: `app.ai.AIService` accepts `StorePort` and `ModelPort`, so the bounded tool loop can be tested with fakes without an HTTP server or real key.
- **Persistence port/adapter**: `app.ports.StorePort` is the storage contract; `app.adapters.SqliteStoreAdapter` delegates to `app.store.Store`, the only module that opens SQLite connections and owns migrations.
- **Model port/adapter**: `app.ports.ModelPort` is the completion/probe contract; `app.adapters.HttpModelAdapter` wraps `app.model`, which uses an OpenAI-compatible `/chat/completions`, refuses redirects, caps responses at 1 MiB, and bounds timeout/tokens.
- **Secret adapter**: `app.security` AES-GCM with a database-adjacent key file or `AGENT_RELAY_SECRET_KEY`.
- **Domain**: `app.domain` has no network or database access; routing, merge, coverage and local capabilities stay deterministic.

## Invariants

- Routing is deterministic and derived only from declared roles, skills and tasks.
- A conflict is not silently resolved: the first candidate is shown, but the job remains `partial` and `checks` marks it `block`.
- Merge only accepts known task names; unknown names stay outside coverage.
- Local observe recomputes coverage from known tasks; remote model notes are appended but cannot rewrite `merged`, `missing`, `unknown` or `authoritative`.
- BYOK preview reads the job and settings in one SQLite snapshot, then freezes the destination, model, timeout, output limit, complete messages and config generation before rendering the confirmation. Every step is a new pending row with the complete message and task/config/send digests.
- A step can call only `read_job`, `read_observed_output` or `finish`; no shell, path or write tool is registered. `finish` before `read_job` is rejected, and at most 4 steps are allowed.
- Confirmation runs inside `BEGIN IMMEDIATE`: it re-reads the current job, settings, key fingerprint, generation and stored request, compares them with the pending snapshot, then issues a claim token. A changed job/config/key/target/message marks the pending stale without a network call; A→B→A config changes still fail because the generation is monotonic.
- Results and terminal state are written in one transaction with the claim token. A late response after a job change is rejected; duplicate completion cannot add a second run.
- A running step older than 120 seconds is marked failed on the next claim; the request is never automatically replayed, so the user must create a new preview.
- API keys are encrypted at rest and never rendered or exported.

## Persistence

Schema 4 adds the monotonic `settings.config_generation` row; schema 3 added `records.updated_at`, pending binding/budget columns (`job_digest`, `config_digest`, `send_digest`, `job_snapshot`, `config_snapshot`, `attempted_at`), and multi-step columns (`session_id`, `step`, `trace`, `claim_token`, `parent_id`) while preserving the 0.1.0 `records` table.

## Known gaps

- No authentication, multi-tenant isolation, SSO or role source. This is a local single-machine workbench.
- No queue/worker or distributed lock; SQLite WAL and `BEGIN IMMEDIATE` are the concurrency boundary.
- An already-sent HTTP request cannot be forcibly aborted. Its late result is discarded by the token and job-digest check.
- No real task executor, real model key, real customer data or screen-reader/WCAG audit.
