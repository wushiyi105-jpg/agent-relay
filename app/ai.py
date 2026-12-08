from __future__ import annotations

import json
import re
import sqlite3
import uuid
from typing import Any

from . import domain, model
from .adapters import HttpModelAdapter
from .ports import ModelPort, StorePort

MAX_STEPS = 4
SYSTEM = (
    "你是 Agent Relay 的多智能体交接审阅助手。你只分析已授权的任务路由快照、"
    "交接链和用户回填结果，不执行真实任务，不创造任务结果。每一步只返回一个 JSON 对象，"
    "不要 Markdown 代码围栏。"
)
INSTRUCTIONS = {
    "plan": (
        '最终返回 {"assignments":[{"task":"原任务名","owner":"角色名","reason":"一句话依据"}],'
        '"note":"一句话"}。必须读取任务快照；每个有候选角色的任务必须且只能出现一次，'
        "owner 必须来自该任务的 candidates；不得改写任务名、技能或角色名。"
    ),
    "judge": (
        '最终返回 {"verdict":"ready|review|blocked","reason":"一句话依据",'
        '"evidence":["最多 4 条证据"]}。ready 只能在无未分配、无冲突且覆盖率已满时给出。'
    ),
    "explain": (
        '最终返回 {"narrative":"不超过 120 字","bottleneck":"角色名",'
        '"critical_path":["任务"],"findings":["最多 4 条"]}。'
    ),
    "generate": (
        '最终返回 {"checklist":["4 到 6 条"],"handoffs":[{"from":"","to":"","task":"",'
        '"message":"","acceptance":""}],"note":"一句话"}。'
    ),
    "observe": (
        '最终返回 {"notes":["候选解释"]}。你只能解释 read_job / read_observed_output '
        "工具的实际返回；证据状态、覆盖率和缺失项由本机重算，不得把候选说法当成已核验结果。"
    ),
}
TOOL_CATALOG = [
    {
        "name": "read_job",
        "description": "读取任务目标、角色、分配、冲突、交接和当前检查项。",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "read_observed_output",
        "description": "读取用户在 observe 页面粘贴的任务回填文本，只读，不接受路径或命令。",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]
STEP_SCHEMA = {
    "action": "read_job | read_observed_output | finish",
    "arguments": "只接受空对象；禁止 shell、文件、网络或写入参数",
    "result": "finish 时放该能力的最终 JSON；工具步骤留空",
}
RULES = [
    "你必须先调用 read_job，才能 finish；不允许凭空给出任务事实。",
    "observe 如需用户回填，调用 read_observed_output；不要请求 shell、文件写入、网络或其他副作用工具。",
    "每一步都会单独展示完整消息并等待用户确认；本次只返回一个步骤。",
    "所有结论必须能追溯到实际工具返回；observe 的覆盖率由本机按已知任务名重算。",
    "最多 4 步；第 4 步必须 finish，否则本机终止。",
]


class AIError(ValueError):
    pass


def snapshot(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "goal": result["goal"],
        "status": result["status"],
        "roles": result["roles"],
        "task_specs": result.get("task_specs", []),
        "plan_source": result.get("plan_source", "local-draft"),
        "assignments": result["assignments"],
        "unassigned": result["unassigned"],
        "conflicts": result["conflicts"],
        "handoffs": result["handoffs"],
        "merged": result.get("merged", {}),
        "coverage": result.get("coverage", 0),
        "metrics": result.get("metrics", {}),
        "checks": result.get("checks", []),
    }


def job_digest(result: dict[str, Any]) -> str:
    return domain.digest(result)


def _observed_output(payload: dict[str, Any]) -> str:
    return str(payload.get("output", ""))


def _read_tool(tool: str, result: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if tool == "read_job":
        data = snapshot(result)
        return {
            "tool": "read_job",
            "chars": len(json.dumps(data, ensure_ascii=False)),
            "digest": domain.digest(data),
            "result": data,
        }
    if tool == "read_observed_output":
        output = _observed_output(payload)
        return {
            "tool": "read_observed_output",
            "empty": not bool(output),
            "chars": len(output),
            "digest": domain.digest(output),
            "result": output[:20000],
        }
    raise AIError(f"未登记的工具：{tool}")


def execute_tool(tool: str, arguments: Any, result: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if tool not in {item["name"] for item in TOOL_CATALOG}:
        raise AIError(f"未登记的工具：{tool}")
    if arguments not in (None, {}):
        raise AIError("工具不接受参数，拒绝任意 shell/路径/网络输入")
    return _read_tool(tool, result, payload)


def messages_for(
    capability: str,
    observations: list[dict[str, Any]],
    step: int,
    *,
    max_steps: int = MAX_STEPS,
) -> list[dict[str, str]]:
    if capability not in INSTRUCTIONS:
        raise AIError("未知能力")
    user: dict[str, Any] = {
        "task": capability,
        "instruction": INSTRUCTIONS[capability],
        "tools": TOOL_CATALOG,
        "tool_observations": observations,
        "step_schema": STEP_SCHEMA,
        "step": step,
        "max_steps": max_steps,
        "rules": RULES,
    }
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]


def preview_text(result: dict[str, Any], capability: str, request: dict[str, Any]) -> str:
    label = "模型规划路由" if capability == "plan" else next(
        item["label"] for item in domain.CAPABILITIES if item["key"] == capability
    )
    return (
        f"将把《{result['goal']}》的「{label}」拆成最多 {MAX_STEPS} 个只读步骤，"
        f"逐步发送到 {request['endpoint']}（基础地址 {request['base_url']}），"
        f"模型 {request['model']}，超时 {request['timeout']} 秒，最大输出 {request['max_tokens']} tokens。"
        "每一步都会单独展示完整消息，确认前不会联网；模型只能读取任务快照或用户回填，不能执行任务。"
    )


def request_for(settings: dict[str, Any], messages: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "base_url": settings["base_url"],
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
    if capability == "plan":
        raise AIError("核心路由规划必须使用模型，本地规则只能保留为草稿")
    output = domain.capability(job["result"], capability, payload or {})
    output["authoritative"] = False
    output["_meta"] = {
        "provider": "local",
        "model": "",
        "authoritative": False,
        "local_rule_draft": True,
        "tools": [],
        "tool_trace": [],
    }
    return store.save_run(job["id"], capability, payload or {}, output, provider="local")


def preview(store: Any, job: dict[str, Any], capability: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    if capability not in INSTRUCTIONS:
        raise AIError("未知能力")
    payload = payload or {}
    context = store.preview_context(job["id"])
    job = context["job"]
    settings = context["settings"]
    if capability == "plan":
        if settings["mode"] != "byok" or not settings.get("_api_key"):
            raise AIError("模型不可用：核心路由需要先在模型设置中配置并保存 BYOK Key")
        if job["result"].get("status") != "draft":
            raise AIError("只有本地草稿可以重新执行模型规划")
    elif settings["mode"] != "byok":
        return {"kind": "run", "run": run_local(store, job, capability, payload)}
    messages = messages_for(capability, [], 0)
    request = request_for(settings, messages)
    session_id = uuid.uuid4().hex[:12]
    pending = store.create_pending(
        job_id=job["id"],
        capability=capability,
        payload=payload,
        messages=messages,
        preview=preview_text(job["result"], capability, request),
        request=request,
        job_digest=job_digest(job["result"]),
        config_digest=context["config_digest"],
        send_digest=send_digest(messages),
        job_snapshot=snapshot(job["result"]),
        config_snapshot=context["config_snapshot"],
        session_id=session_id,
        step=0,
        trace=[],
    )
    return {"kind": "pending", "pending": pending}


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


def _parse_step(content: str) -> dict[str, Any]:
    data = _extract_json(content)
    action = str(data.get("action", "")).strip()
    if action not in {"read_job", "read_observed_output", "finish"}:
        raise AIError("模型步骤 action 不合法")
    arguments = data.get("arguments", {})
    result = data.get("result", {})
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict) or not isinstance(result, dict):
        raise AIError("模型步骤的 arguments/result 必须是对象")
    return {"action": action, "arguments": arguments, "result": result}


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
    data = _extract_json(content)
    if capability == "plan":
        return domain.apply_plan(job_result, data)
    return _parse_output(data, capability, job_result, payload or {})


def _trace_entry(step: int, action: str, observation: dict[str, Any]) -> dict[str, Any]:
    return {
        "step": step,
        "action": action,
        "tool": observation["tool"],
        "result": observation,
    }


def confirm(store: StorePort, pending: dict[str, Any], model_port: ModelPort | None = None) -> dict[str, Any]:
    claimed = store.claim_authorized(pending["id"], pending["job_id"])
    settings = claimed["settings"]
    job = claimed["job"]
    pending = claimed["pending"]
    token = claimed["claim_token"]
    trace = list(pending.get("trace") or [])
    step = int(pending.get("step", 0))
    port = model_port or HttpModelAdapter()
    try:
        response = port.complete(
            base_url=settings["base_url"],
            api_key=settings["_api_key"],
            model=settings["model_name"],
            messages=pending["messages"],
            max_tokens=int(settings["max_output_tokens"]),
            timeout=float(settings["timeout_seconds"]),
        )
        step_data = _parse_step(response.content)
        action = step_data["action"]

        if action == "finish":
            if not any(item.get("action") == "read_job" for item in trace):
                raise AIError("模型未读取任务快照就尝试结束，已拒绝")
            if pending["capability"] == "plan":
                try:
                    applied = domain.apply_plan(job["result"], step_data["result"])
                except (TypeError, ValueError) as exc:
                    raise AIError(str(exc)) from exc
                output = {
                    "assignments": applied["assignments"],
                    "unassigned": applied["unassigned"],
                    "plan_note": applied.get("plan_note", ""),
                    "status": applied["status"],
                    "plan_source": "model",
                    "_meta": {
                        "provider": "byok",
                        "model": settings["model_name"],
                        "input_tokens": response.input_tokens,
                        "output_tokens": response.output_tokens,
                        "latency_ms": response.latency_ms,
                        "steps": step + 1,
                        "tools": [item["tool"] for item in trace] + ["finish"],
                        "tool_trace": trace,
                    },
                }
                return {
                    "kind": "run",
                    "run": store.complete_plan_with_run(
                        pending["id"],
                        token,
                        claimed["job_digest"],
                        payload=pending["payload"],
                        output=output,
                        job_result=applied,
                        model_name=settings["model_name"],
                        latency_ms=response.latency_ms,
                        input_tokens=response.input_tokens,
                        output_tokens=response.output_tokens,
                    ),
                }
            output = _parse_output(step_data["result"], pending["capability"], job["result"], pending["payload"])
            output["_meta"] = {
                "provider": "byok",
                "model": settings["model_name"],
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "latency_ms": response.latency_ms,
                "steps": step + 1,
                "tools": [item["tool"] for item in trace] + ["finish"],
                "tool_trace": trace,
            }
            return {
                "kind": "run",
                "run": store.complete_pending_with_run(
                    pending["id"],
                    token,
                    claimed["job_digest"],
                    capability=pending["capability"],
                    payload=pending["payload"],
                    output=output,
                    model_name=settings["model_name"],
                    latency_ms=response.latency_ms,
                    input_tokens=response.input_tokens,
                    output_tokens=response.output_tokens,
                ),
            }

        if step + 1 >= MAX_STEPS:
            raise AIError("已达 4 步上限，模型仍未结束")
        observation = execute_tool(action, step_data["arguments"], job["result"], pending["payload"])
        trace.append(_trace_entry(step, action, observation))
        next_step = step + 1
        messages = messages_for(pending["capability"], [item["result"] for item in trace], next_step)
        next_request = request_for(settings, messages)
        next_pending = store.complete_step(
            pending["id"],
            token,
            claimed["job_digest"],
            next_pending={
                "payload": pending["payload"],
                "messages": messages,
                "preview": (
                    f"第 {next_step + 1}/{MAX_STEPS} 步：已执行只读工具 {action}。"
                    f"目的地 {next_request['endpoint']}，模型 {next_request['model']}，"
                    f"超时 {next_request['timeout']} 秒；确认后再发送下一步，模型仍不能执行任务。"
                ),
                "request": next_request,
                "send_digest": send_digest(messages),
                "job_snapshot": snapshot(job["result"]),
                "config_snapshot": pending["config_snapshot"],
                "session_id": pending["session_id"],
                "step": next_step,
                "trace": trace,
            },
        )
        return {"kind": "pending", "pending": next_pending}
    except (model.ModelError, AIError, ValueError, TypeError, sqlite3.Error) as exc:
        store.fail_pending(pending["id"], token, str(exc))
        raise


class AIService:
    """Application service with injected storage and model ports."""

    def __init__(self, store: StorePort, model_port: ModelPort | None = None):
        self.store = store
        self.model_port = model_port or HttpModelAdapter()

    def preview(
        self,
        job: dict[str, Any],
        capability: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return preview(self.store, job, capability, payload)

    def confirm(self, pending: dict[str, Any]) -> dict[str, Any]:
        return confirm(self.store, pending, self.model_port)

    def run_local(
        self,
        job: dict[str, Any],
        capability: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return run_local(self.store, job, capability, payload)
