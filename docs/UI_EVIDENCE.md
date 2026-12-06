# UI Evidence

CI starts the real HTTP handler with a temporary SQLite database, creates a job through `/jobs/create`, merges all tasks, and runs the four local capabilities. It then captures full-page PNGs at:

- 1280 px: workbench, new job, job detail, settings, audit, observe run
- 390 px: job detail, workbench, new job
- 360 px: job detail

`manifest.json` records path, viewport, actual pixel size, bytes, SHA-256, the job id, and the four run ids. The exporter is also fetched and checked for key-like strings.

Not covered: screen reader, full WCAG audit, real model network, mobile touch gestures.
