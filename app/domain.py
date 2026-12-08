from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

TITLE = "Agent Relay"
TAGLINE = "把目标拆成角色任务，按技能路由，记录每一次交接与合并覆盖率。"
VERSION = "0.4.0"
KIND = "relay_job"
CAPABILITIES = [
    {"key": "judge", "label": "判断", "hint": "判断交接链是否可进入执行"},
    {"key": "explain", "label": "解释", "hint": "解释路由、瓶颈和交接风险"},
    {"key": "generate", "label": "生成", "hint": "生成交接说明与验收清单"},
    {"key": "observe", "label": "观察", "hint": "把任务回填结果转为覆盖率证据"},
]
FIELDS = [
    {
        "name": "goal",
        "label": "目标",
        "type": "text",
        "required": True,
        "placeholder": "完成一份竞品分析",
        "maxlength": 120,
    },
    {
        "name": "roles",
        "label": "角色（每行：角色: 技能1,技能2）",
        "type": "textarea",
        "required": True,
        "placeholder": "researcher: search,read\nwriter: write,edit\nreviewer: review",
    },
    {
        "name": "tasks",
        "label": "任务（每行：任务 | 所需技能）",
        "type": "textarea",
        "required": True,
        "placeholder": "收集资料 | search\n整理矩阵 | read\n写结论 | write\n核对引用 | review",
    },
]
ACTIONS = [{"value": "merge", "label": "合并任务结果并重算覆盖率"}]
DEFAULT_ROLES = "researcher: search,read\nwriter: write,edit\nreviewer: review"
DEFAULT_TASKS = (
    "收集竞品资料 | search\n"
    "整理对比矩阵 | read\n"
    "撰写分析结论 | write\n"
    "核对引用与措辞 | review"
)
STATUS_LABEL = {
    "draft": "本地草稿",
    "routed": "已路由",
    "partial": "待补齐",
    "merged": "已合并",
    "running": "执行中",
    "failed": "失败",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _text(value: Any, label: str, limit: int, *, default: str = "") -> str:
    text = str(value if value not in (None, "") else default).strip()
    if not text:
        raise ValueError(f"{label}不能为空")
    if len(text) > limit:
        raise ValueError(f"{label}不能超过 {limit} 个字符")
    return text


def _lines(raw: Any, label: str) -> list[str]:
    lines = [line.strip() for line in str(raw or "").splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{label}至少需要一行")
    return lines


def _roles(raw: Any) -> dict[str, list[str]]:
    roles: dict[str, list[str]] = {}
    for line_no, line in enumerate(_lines(raw, "角色"), 1):
        name, sep, skills_raw = line.partition(":")
        name = name.strip()
        if not sep or not name or not skills_raw.strip():
            raise ValueError(f"第 {line_no} 行角色格式必须是 角色: 技能1,技能2")
        if len(name) > 40:
            raise ValueError(f"第 {line_no} 行角色名过长")
        if name in roles:
            raise ValueError(f"角色不能重复：{name}")
        skills = [skill.strip() for skill in skills_raw.split(",") if skill.strip()]
        if not skills:
            raise ValueError(f"角色 {name} 至少需要一个技能")
        if len(skills) > 8:
            raise ValueError(f"角色 {name} 的技能不能超过 8 个")
        roles[name] = list(dict.fromkeys(skills))
    if len(roles) > 12:
        raise ValueError("角色不能超过 12 个")
    return roles


def _tasks(raw: Any) -> list[dict[str, str]]:
    tasks: list[dict[str, str]] = []
    seen: set[str] = set()
    for line_no, line in enumerate(_lines(raw, "任务"), 1):
        parts = [part.strip() for part in line.split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            raise ValueError(f"第 {line_no} 行任务格式必须是 任务 | 技能")
        name, skill = parts[0], parts[1]
        if len(name) > 80:
            raise ValueError(f"第 {line_no} 行任务名过长")
        if len(skill) > 40:
            raise ValueError(f"第 {line_no} 行技能名过长")
        if name in seen:
            raise ValueError(f"任务不能重复：{name}")
        seen.add(name)
        tasks.append({"name": name, "skill": skill})
    if len(tasks) > 60:
        raise ValueError("任务不能超过 60 个")
    return tasks


def _metrics(result: dict[str, Any]) -> dict[str, Any]:
    assignments = result["assignments"]
    merged = result.get("merged", {})
    covered = [item for item in assignments if merged.get(item["task"])]
    return {
        "roles": len(result["roles"]),
        "tasks": len(assignments) + len(result["unassigned"]),
        "assigned": len(assignments),
        "unassigned": len(result["unassigned"]),
        "conflicts": len(result["conflicts"]),
        "handoffs": len(result["handoffs"]),
        "coverage": round(len(covered) / len(assignments), 2) if assignments else 0,
        "merged": len(covered),
    }


def _checks(result: dict[str, Any]) -> list[dict[str, str]]:
    source = result.get("plan_source", "local-draft")
    source_status = "pass" if source == "model" else "warn"
    source_detail = {
        "model": "核心路由由模型规划，经本机按角色/技能校验",
        "manual": "手工确认路由，未由模型规划；导出会保留此标记",
        "local-draft": "仅本地规则草稿，核心路由尚未由模型完成",
    }.get(source, "未知路由来源")
    checks = [
        {
            "key": "plan",
            "label": "核心路由来源",
            "status": "block" if source == "local-draft" else source_status,
            "detail": source_detail,
        },
        {
            "key": "goal",
            "label": "目标已填写",
            "status": "pass" if result.get("goal") else "warn",
            "detail": result.get("goal") or "缺少目标",
        },
        {
            "key": "unassigned",
            "label": "技能均有负责人",
            "status": "pass" if not result["unassigned"] else "block",
            "detail": "所有任务均已匹配角色"
            if not result["unassigned"]
            else "未分配：" + "、".join(task["task"] for task in result["unassigned"]),
        },
        {
            "key": "conflicts",
            "label": "技能负责人唯一",
            "status": "pass" if not result["conflicts"] else "block",
            "detail": "每个技能只匹配一个角色"
            if not result["conflicts"]
            else "需人工裁决：" + "、".join(item["task"] for item in result["conflicts"]),
        },
        {
            "key": "handoffs",
            "label": "交接链可说明",
            "status": "pass" if result["handoffs"] or len(result["assignments"]) <= 1 else "warn",
            "detail": f"{len(result['handoffs'])} 次跨角色交接"
            if result["handoffs"]
            else "没有跨角色交接",
        },
        {
            "key": "coverage",
            "label": "结果覆盖率",
            "status": "pass" if result.get("coverage", 0) >= 1 else "warn",
            "detail": f"{int(result.get('coverage', 0) * 100)}% 已合并",
        },
    ]
    return checks


def create(payload: dict[str, Any], existing: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    role_map = _roles(payload.get("roles", ""))
    tasks = _tasks(payload.get("tasks", ""))
    assignments: list[dict[str, Any]] = []
    unassigned: list[dict[str, str]] = []
    conflicts: list[dict[str, Any]] = []

    for task in tasks:
        owners = [name for name, skills in role_map.items() if task["skill"] in skills]
        if not owners:
            unassigned.append({"task": task["name"], "skill": task["skill"], "reason": "没有角色拥有该技能"})
            continue
        if len(owners) > 1:
            conflicts.append(
                {
                    "task": task["name"],
                    "skill": task["skill"],
                    "candidates": owners,
                    "owner": owners[0],
                }
            )
        assignments.append(
            {
                "task": task["name"],
                "skill": task["skill"],
                "owner": owners[0],
                "candidates": owners,
            }
        )

    handoffs = []
    for index in range(1, len(assignments)):
        previous, current = assignments[index - 1], assignments[index]
        if previous["owner"] != current["owner"]:
            handoffs.append(
                {
                    "sequence": len(handoffs) + 1,
                    "from": previous["owner"],
                    "to": current["owner"],
                    "task": current["task"],
                    "skill": current["skill"],
                    "after": previous["task"],
                }
            )

    result: dict[str, Any] = {
        "goal": _text(payload.get("goal"), "目标", 120),
        "roles": role_map,
        "task_specs": tasks,
        "assignments": assignments,
        "unassigned": unassigned,
        "conflicts": conflicts,
        "handoffs": handoffs,
        "merged": {},
        "coverage": 0.0,
        "status": "draft",
        "plan_source": "local-draft",
        "authoritative": False,
        "summary": "本地规则草稿，核心路由尚未由模型规划",
        "checks": [],
        "created_at": _now(),
    }
    result["metrics"] = _metrics(result)
    result["checks"] = _checks(result)
    result["summary"] = (
        f"{result['goal']}: 本地草稿已识别 {len(assignments)}/{len(tasks)} 个可分配任务，"
        "等待模型规划后成为正式路由"
    )
    return result


def _handoffs(assignments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    handoffs = []
    for index in range(1, len(assignments)):
        previous, current = assignments[index - 1], assignments[index]
        if previous["owner"] != current["owner"]:
            handoffs.append(
                {
                    "sequence": len(handoffs) + 1,
                    "from": previous["owner"],
                    "to": current["owner"],
                    "task": current["task"],
                    "skill": current["skill"],
                    "after": previous["task"],
                }
            )
    return handoffs


def apply_plan(draft: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Validate a model-proposed owner for every task and build the official route."""
    specs = draft.get("task_specs") or []
    roles = draft.get("roles") or {}
    if not specs or not roles:
        raise ValueError("草稿缺少任务或角色，不能应用模型规划")
    raw_assignments = data.get("assignments")
    if not isinstance(raw_assignments, list) or not raw_assignments:
        raise ValueError("模型规划必须返回非空 assignments 数组")
    chosen: dict[str, dict[str, Any]] = {}
    for item in raw_assignments[:60]:
        if not isinstance(item, dict):
            raise TypeError("模型规划的 assignments 每一项必须是对象")
        task = str(item.get("task", "")).strip()
        owner = str(item.get("owner", "")).strip()
        reason = str(item.get("reason", "")).strip()[:300]
        if not task or not owner:
            raise ValueError("模型规划的每一项必须包含 task 和 owner")
        if task in chosen:
            raise ValueError(f"模型规划重复分配任务：{task}")
        chosen[task] = {"owner": owner, "reason": reason}

    known = {item["name"] for item in specs}
    extra = sorted(set(chosen) - known)
    if extra:
        raise ValueError("模型规划包含未知任务：" + "、".join(extra))

    assignments: list[dict[str, Any]] = []
    unassigned: list[dict[str, str]] = []
    for spec in specs:
        task, skill = spec["name"], spec["skill"]
        candidates = [name for name, skills in roles.items() if skill in skills]
        if not candidates:
            if task in chosen:
                raise ValueError(f"任务「{task}」没有具备技能「{skill}」的角色，模型不应指定负责人")
            unassigned.append({"task": task, "skill": skill, "reason": "没有角色拥有该技能"})
            continue
        if task not in chosen:
            raise ValueError(f"模型规划遗漏任务：{task}")
        owner = chosen[task]["owner"]
        if owner not in candidates:
            raise ValueError(f"任务「{task}」的负责人「{owner}」不具备技能「{skill}」")
        assignments.append(
            {
                "task": task,
                "skill": skill,
                "owner": owner,
                "candidates": candidates,
                "plan_reason": chosen[task]["reason"],
            }
        )

    result = dict(draft)
    result["assignments"] = assignments
    result["unassigned"] = unassigned
    result["conflicts"] = []
    result["handoffs"] = _handoffs(assignments)
    result["status"] = "routed" if not unassigned else "partial"
    result["plan_source"] = "model"
    result["plan_note"] = str(data.get("note", "")).strip()[:500]
    result["planned_at"] = _now()
    result["authoritative"] = True
    result["summary"] = (
        f"{result['goal']}: 模型规划 {len(assignments)}/{len(specs)} 项，"
        f"{len(result['handoffs'])} 次交接"
        + (f"；{result['plan_note']}" if result["plan_note"] else "")
    )
    result["metrics"] = _metrics(result)
    result["checks"] = _checks(result)
    return result


def manual_route(draft: dict[str, Any]) -> dict[str, Any]:
    """Explicitly accept the local route as a manual, non-model fallback."""
    if draft.get("plan_source") != "local-draft" or draft.get("status") != "draft":
        raise ValueError("只有本地草稿可以手工确认路由")
    result = dict(draft)
    result["plan_source"] = "manual"
    result["authoritative"] = True
    result["planned_at"] = _now()
    result["status"] = "routed" if not result["unassigned"] and not result["conflicts"] else "partial"
    result["summary"] = f"{result['goal']}: 手工确认本地路由（非模型规划）"
    result["checks"] = _checks(result)
    return result


def _merge_lines(raw: Any) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in str(raw or "").splitlines():
        if "=" not in line:
            continue
        task, value = line.split("=", 1)
        task, value = task.strip(), value.strip()
        if task and value:
            values[task] = value
    return values


def act(record: dict[str, Any], action: str, form: dict[str, Any]) -> dict[str, Any]:
    if action != "merge":
        raise ValueError("未知操作")
    result = dict(record["result"])
    if result.get("status") == "draft" or result.get("plan_source") == "local-draft":
        raise ValueError("核心路由还是本地草稿，必须先完成模型规划或显式确认手工路由")
    known = {item["task"] for item in result["assignments"]}
    supplied = _merge_lines(form.get("note", ""))
    unknown = sorted(set(supplied) - known)
    merged = {task: value for task, value in supplied.items() if task in known}
    result["merged"] = merged
    result["coverage"] = round(len(merged) / len(result["assignments"]), 2) if result["assignments"] else 0
    result["status"] = "merged" if result["assignments"] and len(merged) == len(result["assignments"]) else "partial"
    result["unknown_results"] = unknown
    result["metrics"] = _metrics(result)
    result["checks"] = _checks(result)
    result["summary"] = (
        f"{result['goal']}: 覆盖率 {int(result['coverage'] * 100)}%"
        if result["assignments"]
        else f"{result['goal']}: 没有可合并任务"
    )
    return result


def _coverage_from_output(result: dict[str, Any], output: str) -> dict[str, Any]:
    known = {item["task"] for item in result["assignments"]}
    supplied = _merge_lines(output)
    merged = {task: value for task, value in supplied.items() if task in known}
    unknown = sorted(set(supplied) - known)
    missing = [task for task in known if task not in merged]
    coverage = round(len(merged) / len(known), 2) if known else 0
    return {
        "status": "verified" if known and not missing and not unknown else "unverified",
        "merged": merged,
        "coverage": coverage,
        "missing": missing,
        "unknown": unknown,
        "authoritative": True,
    }


def capability(result: dict[str, Any], key: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    if key == "judge":
        if result.get("status") == "draft":
            return {
                "verdict": "blocked",
                "reason": "核心路由尚未由模型规划，本地规则草稿不能判为可执行",
                "evidence": [f"目标：{result['goal']}", "路由来源：local-draft"],
            }
        blocking = []
        if result["unassigned"]:
            blocking.append(f"{len(result['unassigned'])} 个任务没有负责人")
        if result["conflicts"]:
            blocking.append(f"{len(result['conflicts'])} 个技能有多个候选人")
        verdict = "blocked" if blocking else ("ready" if result.get("coverage", 0) >= 1 else "review")
        evidence = [
            f"目标：{result['goal']}",
            f"已分配 {len(result['assignments'])}/{result['metrics']['tasks']} 个任务",
            f"跨角色交接 {len(result['handoffs'])} 次",
        ]
        if blocking:
            evidence.extend(blocking)
        return {
            "verdict": verdict,
            "reason": "；".join(blocking) if blocking else "路由无缺口，可以进入执行评审",
            "evidence": evidence[:6],
        }
    if key == "explain":
        counts: dict[str, int] = {}
        for item in result["assignments"]:
            counts[item["owner"]] = counts.get(item["owner"], 0) + 1
        bottleneck = max(counts, key=counts.get) if counts else "无"
        chain = (
            " → ".join([result["assignments"][0]["owner"]] + [item["to"] for item in result["handoffs"]])
            if result["assignments"]
            else "无"
        )
        findings = [
            f"角色链：{chain}",
            f"任务最多的角色：{bottleneck}（{counts.get(bottleneck, 0)} 项）",
            f"未分配 {len(result['unassigned'])} 项，冲突 {len(result['conflicts'])} 项",
        ]
        return {
            "narrative": f"这条交接链把「{result['goal']}」拆成 {len(result['assignments'])} 个已验证路由的任务。",
            "bottleneck": bottleneck,
            "critical_path": [item["task"] for item in result["assignments"]],
            "findings": findings,
        }
    if key == "generate":
        handoffs = []
        for item in result["handoffs"]:
            handoffs.append(
                {
                    "sequence": item["sequence"],
                    "from": item["from"],
                    "to": item["to"],
                    "task": item["task"],
                    "message": (
                        f"{item['from']} 已完成「{item['after']}」，请 {item['to']} 接手"
                        f"「{item['task']}」（技能：{item['skill']}）。"
                    ),
                    "acceptance": f"「{item['task']}」有明确结果，且能追溯到 {item['skill']} 技能。",
                }
            )
        return {
            "checklist": [
                "每个任务都有唯一负责人和所需技能",
                "每次跨角色交接都说明上游产物和下游输入",
                "读者能在交接链中定位最终结论",
                "合并结果逐项回填，未回填项保持缺失",
                "所有引用和措辞由 reviewer 复核",
            ],
            "handoffs": handoffs,
            "note": "生成内容只作交接草案，实际结果仍需逐项回填。",
        }
    if key == "observe":
        observed = _coverage_from_output(result, str(payload.get("output", "")))
        observed["notes"] = [
            f"已识别 {len(observed['merged'])} 个任务结果",
            f"覆盖率 {int(observed['coverage'] * 100)}%",
        ]
        if observed["missing"]:
            observed["notes"].append("缺失：" + "、".join(observed["missing"]))
        if observed["unknown"]:
            observed["notes"].append("未知任务：" + "、".join(observed["unknown"]))
        return observed
    raise ValueError("未知能力")


def demo() -> dict[str, Any]:
    created = create({"goal": "竞品分析", "roles": DEFAULT_ROLES, "tasks": DEFAULT_TASKS})
    confirmed = manual_route(created)
    merged = act(
        {"result": confirmed},
        "merge",
        {
            "note": "收集竞品资料=已收集 4 家\n整理对比矩阵=已完成\n"
            "撰写分析结论=已写\n核对引用与措辞=已复核"
        },
    )
    return {"created": created, "manual": confirmed, "action": merged}
