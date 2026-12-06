# UI Evidence

CI starts the real HTTP handler with a temporary SQLite database, creates a job through `/jobs/create`, merges all tasks, and runs the four local capabilities. It then captures full-page PNGs at:

- 1280 px: workbench, new job, job detail, settings, audit, observe run, keyboard focus, pending step
- 768 px: job detail, new job
- 390 px: job detail, workbench, new job, pending step
- 360 px: job detail

`manifest.json` records path, viewport, actual pixel size, bytes, SHA-256, the job id, the four run ids, `horizontal_overflow=false`, `keyboard_flow` (tab steps, reached `/jobs/new`, focus outline), `pending_preview` (step/status, no model send) and `mobile_export` (same bytes and SHA-256 as desktop). The exporter is fetched and checked for key-like strings.

Not covered: screen reader, full WCAG audit, real model network, mobile touch gestures.
