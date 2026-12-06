# UI Evidence

CI starts the real HTTP handler with a temporary SQLite database, creates a job through `/jobs/create`, merges all tasks, and runs the four local capabilities. It also drives a keyboard-only main flow (new form, create, merge, export) and a two-step pending confirmation against an ephemeral synthetic OpenAI-compatible endpoint. It then captures full-page PNGs at:

- 1280 px: workbench, new job, job detail, settings, audit, observe run, keyboard focus, keyboard-filled form, keyboard-created detail, pending step, keyboard pending confirmation, keyboard run
- 768 px: job detail, new job
- 390 px: job detail, workbench, new job, pending step
- 360 px: job detail

`manifest.json` records path, viewport, actual pixel size, bytes, SHA-256, the job id, the four run ids, `horizontal_overflow=false`, `tablet_768`, `keyboard_flow` (new form, merge, export, focus outline), `keyboard_confirm` (two synthetic confirmations and run id), `pending_preview` (step/status, exact endpoint/model, message SHA-256 and config generation), and `mobile_export` (same bytes and SHA-256 as desktop). `model_sent=false` refers to real model calls; `synthetic_model_sent=true` records the local synthetic HTTP endpoint. The exporter is fetched and checked for key-like strings.

Not covered: screen reader, full WCAG audit, real model network, real identity, mobile touch gestures.
