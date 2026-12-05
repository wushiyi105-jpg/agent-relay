TITLE = "Agent Relay"
TAGLINE = "把任务按技能路由给专业智能体，记录角色泳道与交接，并核对合并覆盖率。"
KIND = "relay_job"
FIELDS = [
    {"name": "goal", "label": "目标", "type": "text", "required": True, "placeholder": "完成一份竞品分析"},
    {"name": "roles", "label": "角色（每行：角色: 技能1,技能2）", "type": "textarea", "required": True, "placeholder": "researcher: search,read\nwriter: write"},
    {"name": "tasks", "label": "任务（每行：任务 | 所需技能）", "type": "textarea", "required": True, "placeholder": "收集资料 | search\n写结论 | write"},
]
ACTIONS = [{"value": "merge", "label": "合并结果并计算覆盖率"}]


def _roles(raw):
    roles = {}
    for line in str(raw).splitlines():
        if not line.strip():
            continue
        name, _, skills = line.partition(":")
        if not name.strip() or not skills.strip():
            raise ValueError("角色格式必须是 角色: 技能1,技能2")
        roles[name.strip()] = [s.strip() for s in skills.split(",") if s.strip()]
    if not roles:
        raise ValueError("至少需要一个角色")
    return roles


def _tasks(raw):
    tasks = []
    for line in str(raw).splitlines():
        if not line.strip():
            continue
        name, _, skill = line.partition("|")
        if not name.strip() or not skill.strip():
            raise ValueError("任务格式必须是 任务 | 技能")
        tasks.append({"name": name.strip(), "skill": skill.strip()})
    if not tasks:
        raise ValueError("至少需要一个任务")
    return tasks


def create(p, existing=None):
    roles = _roles(p.get("roles", ""))
    tasks = _tasks(p.get("tasks", ""))
    assignments = []
    unassigned = []
    for task in tasks:
        owner = next((name for name, skills in roles.items() if task["skill"] in skills), None)
        if owner:
            assignments.append({"task": task["name"], "skill": task["skill"], "owner": owner})
        else:
            unassigned.append(task)
    handoffs = [
        {"from": assignments[i - 1]["owner"], "to": assignments[i]["owner"], "task": assignments[i]["task"]}
        for i in range(1, len(assignments))
    ]
    return {
        "goal": p.get("goal", ""),
        "roles": roles,
        "assignments": assignments,
        "unassigned": unassigned,
        "handoffs": handoffs,
        "status": "routed" if not unassigned else "partial",
        "summary": f"{p.get('goal', '')}: {len(assignments)}/{len(tasks)} 已分配",
    }


def act(record, action, form):
    if action != "merge":
        raise ValueError("未知操作")
    results = {}
    for line in str(form.get("note", "")).splitlines():
        if "=" in line:
            task, value = line.split("=", 1)
            results[task.strip()] = value.strip()
    assignments = record["result"]["assignments"]
    covered = [a for a in assignments if results.get(a["task"])]
    result = dict(record["result"])
    result["merged"] = {a["task"]: results[a["task"]] for a in covered}
    result["coverage"] = round(len(covered) / len(assignments), 2) if assignments else 0
    result["status"] = "merged" if len(covered) == len(assignments) else "partial"
    result["summary"] = f"{result['goal']}: 覆盖率 {int(result['coverage'] * 100)}%"
    return result


def demo():
    created = create({"goal": "竞品分析", "roles": "researcher: search,read\nwriter: write", "tasks": "收集资料 | search\n写结论 | write"})
    return {"created": created, "action": act({"result": created}, "merge", {"note": "收集资料=已收集\n写结论=已写"})}
