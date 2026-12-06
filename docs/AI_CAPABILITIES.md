# AI Capabilities

| Capability | Local deterministic baseline | BYOK |
| --- | --- | --- |
| 判断 judge | verdict from unassigned, conflicts and coverage | bounded tool loop, final JSON `verdict/reason/evidence`; structure checked |
| 解释 explain | role chain, bottleneck, findings | bounded tool loop, final JSON `narrative/bottleneck/critical_path/findings` |
| 生成 generate | handoff messages and acceptance checklist | bounded tool loop, final JSON `checklist/handoffs/note` |
| 观察 observe | parse `task=result`, recompute coverage, missing and unknown | reads real tool results, final model notes only; local evidence remains authoritative |

## Bounded read-only loop

1. Browser posts a capability action.
2. Server creates step 0 pending with an empty observation list and the complete message.
3. User confirms; only then the server claims the step and calls the model once.
4. The model returns `{"action":"read_job|read_observed_output|finish","arguments":{},"result":{}}`.
5. A tool step executes locally, appends a real observation and creates the next pending row. The next external call needs a new confirmation.
6. `finish` is accepted only after `read_job`; it must happen within 4 steps.

The registered tools are only `read_job` and `read_observed_output`. Unknown actions, non-empty arguments, shell/path/network requests and `finish` before `read_job` are rejected.

## Confirmation and commit boundary

1. `claim_authorized` opens `BEGIN IMMEDIATE`, re-reads the current job result, settings, decrypted key fingerprint and stored messages, and compares them with the pending snapshot.
2. Any change marks the pending `stale`; no HTTP request is sent.
3. A successful claim records `attempted_at` and a random `claim_token`.
4. A tool step closes the current row and inserts the next pending row in one transaction.
5. The final step inserts `ai_runs` and marks `completed` in the same transaction; both require the claim token and unchanged job digest.
6. Late, duplicate or cancelled results cannot overwrite a newer terminal state.

## Explicit non-claims

- No real model key is used in CI; synthetic HTTP only.
- The local baseline is not a model.
- Model text is not a business result; local recomputation is the evidence.
- An already-sent request cannot be forcibly aborted; only its result is rejected.
- Screen reader and full WCAG are not tested.
