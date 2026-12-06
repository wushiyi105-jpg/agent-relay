from __future__ import annotations

import json
import re
from typing import Any

from . import domain, model

SYSTEM = (
    "你是 Agent Relay 的多智能体交接审阅助手。你只分析已授权的任务路由快照、"
    "交接链和用户回填结果，不执行真实任务，不创造任务结果。必须只返回一个 JSON 对象，"
    "不要 Markdown 代码围栏。"
)
INSTRUCTIONS = {
    "judge": (
        '返回 {"verdict":"ready|review|blocked","reason":"一句话依据",'
        '"evidence":["最多 4 条证据"]}。ready 只能在无未分配、无冲突且覆盖率已满时给出。'
    ),
    "explain": (
        '返回 {"narrative":"不超过 120 字","bottleneck":"角色名",'
        '"critical_path":["任务"],"findings":["最多 4 条"]}。'
    ),
    "generate": (
        '返回 {"checklist":["4 到 6 条"],"handoffs":[{"from":"","to":"","task":"",'
        '"message":"","acceptance":""}],"note":"一句话"}。'
    ),
    "observe": (
        '返回 {"notes":["候选解释"]}。你只能解释已给出的 read_job / read_observed_output '
        "工具结果；证据状态、覆盖率和缺失项由本机重算，不得把候选说法当成已核验结果。"
    ),
}
TOOL_CATALOG = [
    {"name": "read_job", "description": "读取任务目标、角色、分配、冲突、交接和检查项"},
    {"name": "read_observed_output", "description": "读取本次 observe 授权粘贴的任务回填文本"},
]
STEP_SCHEMA = {
    "action": "只允许 read_job、read_observed_output 或 finish；本客户端只发送一次请求",
    "tool_observations": "请求中已附带只读工具结果，模型不得请求额外副作用工具",
    "result": "finish 时放该能力的最终 JSON",
}


class AIError(ValueError):
    pass


def snapshot(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "goal": result["goal"],
        "status": result["status"],
        "roles": result["roles"],
        "assignments": result["assignments"],
        "unassigned": result["unassigned"],
        "conflicts": result["conflicts"],
        "handoffs": result["handoffs"],
        "merged": result.get("merged", {}),
        "coverage": result.get("coverage", 0),
        "metrics": result.get("metrics", {}),
        "checks": result.get("checks", []),
    }


def _tool_observations(result: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    observations = [
        {"tool": "read_job", "result": snapshot(result)},
    ]
    output = str(payload.get("output", ""))
    if output:
        observations.append(
            {
                "tool": "read_observed_output",
                "chars": len(output),
                "digest": domain.digest(output),
                "result": output[:20000],
            }
        )
    return observations


def messages_for(
    result: dict[str, Any],
    capability: str,
    payload: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    if capability not in INSTRUCTIONS:
        raise AIError("未知能力")
    payload = payload or {}
    user: dict[str, Any] = {
        "task": capability,
        "instruction": INSTRUCTIONS[capability],
        "job": snapshot(result),
        "tools": TOOL_CATALOG,
        "tool_observations": _tool_observations(result, payload),
        "step_schema": STEP_SCHEMA,
        "rules": [
            "只读工具结果已经在请求中，不能再请求 shell、文件写入、网络或其他副作用工具。",
            "所有结论必须能追溯到 job 或 tool_observations。",
            "observe 不得创造 PASS/FAIL；覆盖率由本机按已知任务名重算。",
            "最终只返回一个 JSON 对象。",
        ],
    }
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]


def preview_text(result: dict[str, Any], capability: str, settings: dict[str, Any]) -> str:
    label = next(item["label"] for item in domain.CAPABILITIES if item["key"] == capability)
    return (
        f"将把《{result['goal']}》的完整快照和只读工具结果发送给 "
        f"{settings.get('model_name') or '模型'}，执行「{label}」能力。确认前不会联网。"
    )


def request_for(settings: dict[str, Any], messages: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "endpoint": model.endpoint(settings["base_url"]),
        "model": settings["model_name"],
        "messages": messages,
        "max_tokens": int(settings["max_output_tokens"]),
        "timeout": int(settings["timeout_seconds"]),
    }


def send_digest(messages: list[dict[str, str]]) -> str:
    return domain.digest(messages)


def run_local(
    store: Any,
    job: dict[str, Any],
    capability: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    output = domain.capability(job["result"], capability, payload or {})
    output["_meta"] = {"provider": "local", "model": "", "authoritative": False}
    return store.save_run(job["id"], capability, payload or {}, output, provider="local")


def preview(store: Any, job: dict[str, Any], capability: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    if capability not in INSTRUCTIONS:
        raise AIError("未知能力")
    payload = payload or {}
    settings = store.get_settings()
    if settings["mode"] != "byok":
        return {"kind": "run", "run": run_local(store, job, capability, payload)}
    messages = messages_for(job["result"], capability, payload)
    request = request_for(settings, messages)
    return {
        "kind": "pending",
        "pending": store.create_pending(
            job_id=job["id"],
            capability=capability,
            payload=payload,
            messages=messages,
            preview=preview_text(job["result"], capability, settings),
            request=request,
            job_digest=domain.digest(snapshot(job["result"])),
            config_digest=store.config_digest(),
            send_digest=send_digest(messages),
            job_snapshot=snapshot(job["result"]),
            config_snapshot=store.config_snapshot(),
        ),
    }


def _extract_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise AIError("模型没有返回 JSON 对象")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise AIError("模型返回的 JSON 无法解析") from exc
    if not isinstance(data, dict):
        raise AIError("模型返回的 JSON 必须是对象")
    return data


def _parse_output(data: dict[str, Any], capability: str, job_result: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if capability == "judge":
        verdict = str(data.get("verdict", "")).strip()
        if verdict not in {"ready", "review", "blocked"}:
            raise AIError("模型返回的 verdict 不合法")
        return {
            "verdict": verdict,
            "reason": str(data.get("reason", ""))[:500],
            "evidence": [str(item)[:300] for item in (data.get("evidence") or [])][:6],
        }
    if capability == "explain":
        return {
            "narrative": str(data.get("narrative", ""))[:800],
            "bottleneck": str(data.get("bottleneck", ""))[:120],
            "critical_path": [str(item)[:120] for item in (data.get("critical_path") or [])][:60],
            "findings": [str(item)[:300] for item in (data.get("findings") or [])][:6],
        }
    if capability == "generate":
        handoffs = []
        for item in (data.get("handoffs") or [])[:20]:
            if not isinstance(item, dict):
                continue
            handoffs.append(
                {
                    "from": str(item.get("from", ""))[:80],
                    "to": str(item.get("to", ""))[:80],
                    "task": str(item.get("task", ""))[:160],
                    "message": str(item.get("message", ""))[:800],
                    "acceptance": str(item.get("acceptance", ""))[:500],
                }
            )
        return {
            "checklist": [str(item)[:300] for item in (data.get("checklist") or [])][:10],
            "handoffs": handoffs,
            "note": str(data.get("note", ""))[:500],
        }
    if capability == "observe":
        base = domain.capability(job_result, "observe", payload)
        base["model_notes"] = [str(item)[:300] for item in (data.get("notes") or [])][:10]
        base["notes"] = base["notes"] + base["model_notes"]
        base["authoritative"] = True
        return base
    raise AIError("未知能力")


def parse_remote(
    content: str,
    capability: str,
    job_result: dict[str, Any],
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _parse_output(_extract_json(content), capability, job_result, payload or {})


def confirm(store: Any, pending: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    settings = store.get_settings()
    messages = pending["messages"]
    claimed = store.claim_pending(
        pending["id"],
        job["id"],
        int(settings["daily_limit"]),
        job_digest=domain.digest(snapshot(job["result"])),
        config_digest=store.config_digest(),
        send_digest=send_digest(messages),
    )
    try:
        result = model.complete(
            base_url=settings["base_url"],
            api_key=store.get_api_key(),
            model=settings["model_name"],
            messages=messages,
            max_tokens=int(settings["max_output_tokens"]),
            timeout=float(settings["timeout_seconds"]),
        )
        output = parse_remote(result.content, claimed["capability"], job["result"], claimed["payload"])
        output["_meta"] = {
            "provider": "byok",
            "model": settings["model_name"],
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "latency_ms": result.latency_ms,
            "tools": ["read_job"] + (["read_observed_output"] if claimed["payload"].get("output") else []),
        }
        run = store.save_run(
            job["id"],
            claimed["capability"],
            claimed["payload"],
            output,
            provider="byok",
            model=settings["model_name"],
            latency_ms=result.latency_ms,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
        store.complete_pending(claimed["id"])
        return run
    except (model.ModelError, AIError, ValueError) as exc:
        store.fail_pending(claimed["id"], str(exc))
        raise
