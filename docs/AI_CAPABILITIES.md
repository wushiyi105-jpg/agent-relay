# AI Capabilities

| Capability | Local deterministic baseline | BYOK |
| --- | --- | --- |
| 判断 judge | verdict from unassigned, conflicts and coverage | JSON `verdict/reason/evidence`; structure checked |
| 解释 explain | role chain, bottleneck, findings | JSON `narrative/bottleneck/critical_path/findings` |
| 生成 generate | handoff messages and acceptance checklist | JSON `checklist/handoffs/note` |
| 观察 observe | parse `task=result`, recompute coverage, missing and unknown | model notes only; local evidence remains authoritative |

## Confirmation boundary

1. Browser posts a capability action.
2. Server creates a pending preview containing the complete messages and one read-only tool observation (`read_job`, plus `read_observed_output` for observe).
3. Browser displays the full message and job/config/send digests.
4. Only the confirm POST decrypts the key and calls the endpoint once.
5. Any job, config, key or message change before confirm marks the pending request stale and makes no network call.
6. A daily budget is consumed only when the request reaches the send gate.

## Explicit non-claims

- No real model key is used in CI; synthetic HTTP only.
- The local baseline is not a model.
- Model text is not a business result; the local recomputation is the evidence.
- Screen reader and full WCAG are not tested.
