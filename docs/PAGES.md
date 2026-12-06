# Pages

| Path | Purpose | Main state |
| --- | --- | --- |
| `/` | Workbench totals and recent jobs | counts, latest jobs |
| `/jobs/new` | Create a relay job with roles and tasks | prefilled example |
| `/jobs/<id>` | Role lanes, handoff chain, checks, merge, four AI actions | job result + runs |
| `/jobs/<id>/export` | Download job and runs JSON | no secret material |
| `/ai/pending/<id>` | One step's full outbound message, three digests and real tool trace | confirm/cancel |
| `/ai/runs/<id>` | One AI run output, input and read-only tool trace | provider metadata |
| `/audit` | All local and BYOK runs | newest first |
| `/ai/settings` | Local/BYOK settings | key saved/fingerprint only |
| `/api/health` | Schema and version probe | JSON |
| `/api/jobs` | Job list JSON | JSON |
| `/api/jobs/<id>` | Job JSON | JSON |
