from __future__ import annotations

import argparse
import html
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import ai, domain
from .adapters import HttpModelAdapter, SqliteStoreAdapter
from .store import Store

STORE: Store | None = None


def ai_service() -> ai.AIService:
    if STORE is None:
        raise ValueError("store not initialized")
    return ai.AIService(SqliteStoreAdapter(STORE), HttpModelAdapter())


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def badge(status: str) -> str:
    label = domain.STATUS_LABEL.get(status, status)
    return f'<span class="badge badge-{esc(status)}">{esc(label)}</span>'


def render_field(field: dict[str, Any], value: str = "") -> str:
    name = esc(field["name"])
    label = esc(field["label"])
    required = " required" if field.get("required") else ""
    placeholder = esc(field.get("placeholder", ""))
    if field.get("type") == "textarea":
        control = (
            f'<textarea id="{name}" name="{name}" rows="7" placeholder="{placeholder}"'
            f'{required}>{esc(value)}</textarea>'
        )
    elif field.get("type") == "select":
        opts = "".join(
            f'<option value="{esc(item)}"{" selected" if item == value else ""}>{esc(item)}</option>'
            for item in field.get("options", [])
        )
        control = f'<select id="{name}" name="{name}"{required}>{opts}</select>'
    else:
        control = (
            f'<input id="{name}" name="{name}" type="{esc(field.get("type", "text"))}" '
            f'value="{esc(value)}" placeholder="{placeholder}"{required}>'
        )
    hint = f'<small>{esc(field.get("hint", ""))}</small>' if field.get("hint") else ""
    return f'<label for="{name}">{label}{control}{hint}</label>'


def layout(title: str, body: str, active: str = "") -> str:
    nav = [
        ("workbench", "/", "工作台"),
        ("new", "/jobs/new", "新建接力"),
        ("audit", "/audit", "AI 记录"),
        ("settings", "/ai/settings", "模型设置"),
    ]
    links = "".join(
        f'<a class="nav-link{" active" if key == active else ""}" href="{href}">{esc(label)}</a>'
        for key, href, label in nav
    )
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · {esc(domain.TITLE)}</title>
<style>
:root{{--ink:#172033;--muted:#64748b;--line:#dbe3ee;--paper:#f6f8fb;--card:#fff;--brand:#2563eb;--brand-dark:#1e40af;--ok:#047857;--warn:#a16207;--bad:#b91c1c;}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.65 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;overflow-wrap:anywhere}}
a{{color:var(--brand);text-decoration:none}} a:hover{{text-decoration:underline}}
.site-header{{background:#0f172a;color:#e2e8f0;padding:10px 0}}
.site-header .wrap{{max-width:1180px;margin:auto;padding:0 20px;display:flex;align-items:center;gap:22px;flex-wrap:wrap}}
.brand{{font-weight:800;font-size:20px;color:#fff;letter-spacing:.3px}} .brand small{{font-weight:500;color:#94a3b8;font-size:12px}}
.nav{{display:flex;gap:4px;flex-wrap:wrap}} .nav-link{{color:#cbd5e1;padding:7px 10px;border-radius:8px;font-size:14px}}
.nav-link.active,.nav-link:hover{{background:#1e293b;color:#fff;text-decoration:none}}
.wrap{{max-width:1180px;margin:0 auto;padding:24px 20px 48px}}
.hero{{display:flex;justify-content:space-between;gap:18px;align-items:flex-end;margin-bottom:18px}}
.hero h1{{margin:0 0 6px;font-size:30px;line-height:1.2}} .hero p{{margin:0;color:var(--muted);max-width:760px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px;margin:14px 0;box-shadow:0 8px 28px #0f172a0b}}
.card h2{{margin:0 0 12px;font-size:19px}} .card h3{{margin:18px 0 8px;font-size:16px}}
.grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}}
.stat{{background:#f8fafc;border:1px solid var(--line);border-radius:12px;padding:14px}}
.stat b{{display:block;font-size:26px;line-height:1.2}} .stat span{{color:var(--muted);font-size:13px}}
.row{{display:flex;gap:10px;align-items:center;flex-wrap:wrap}} .muted{{color:var(--muted)}} .small{{font-size:13px}}
.badge{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;background:#e2e8f0;color:#334155}}
.badge-routed,.badge-merged,.badge-completed{{background:#d1fae5;color:var(--ok)}} .badge-partial,.badge-pending{{background:#fef3c7;color:var(--warn)}}
.badge-blocked,.badge-failed,.badge-stale,.badge-expired{{background:#fee2e2;color:var(--bad)}}
.badge-running{{background:#dbeafe;color:var(--brand-dark)}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}} th,td{{text-align:left;padding:10px 8px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}} th{{font-size:12px;color:var(--muted);font-weight:700;text-transform:uppercase}}
label{{display:block;margin:12px 0;font-weight:650}} input,textarea,select{{display:block;width:100%;margin-top:6px;padding:10px 11px;border:1px solid #cbd5e1;border-radius:9px;font:inherit;background:#fff;color:var(--ink)}}
textarea{{resize:vertical}} small{{display:block;color:var(--muted);font-weight:400;margin-top:4px}}
.btn{{display:inline-block;background:var(--brand);color:#fff;border:0;border-radius:9px;padding:10px 15px;margin:6px 8px 0 0;font:inherit;font-weight:650;cursor:pointer;max-width:100%}} .btn:hover{{background:var(--brand-dark);text-decoration:none}}
.btn.secondary{{background:#475569}} .btn.ghost{{background:#eef2ff;color:var(--brand-dark)}} .btn.danger{{background:#b91c1c}}
.btn-row{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}}
.check{{padding:9px 11px;border:1px solid var(--line);border-radius:10px;margin:7px 0;background:#f8fafc}} .check-pass{{border-left:4px solid var(--ok)}} .check-warn{{border-left:4px solid #d97706}} .check-block{{border-left:4px solid var(--bad)}}
.lane{{border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:10px 0;background:#fff}} .lane h4{{margin:0 0 6px}} .task{{display:inline-block;background:#eef2ff;color:#3730a3;border-radius:999px;padding:3px 9px;margin:3px 4px 3px 0;font-size:13px}}
.handoff{{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px dashed var(--line)}} .handoff:last-child{{border-bottom:0}} .handoff-no{{width:26px;height:26px;flex:0 0 26px;border-radius:50%;background:#0f172a;color:#fff;display:grid;place-items:center;font-size:12px}}
.trace{{border-left:3px solid #93c5fd;background:#f8fafc;border-radius:0 9px 9px 0;padding:8px 11px;margin:7px 0}}
.run-list{{display:grid;gap:8px}} .run-item{{display:grid;grid-template-columns:1.1fr .5fr .9fr 1.2fr;gap:8px;align-items:center;border:1px solid var(--line);border-radius:10px;padding:9px 11px;background:#f8fafc}} .run-item b{{font-size:14px}} .run-item span{{font-size:13px;color:var(--muted)}}
.job-list{{display:grid;gap:8px}} .job-item{{display:grid;grid-template-columns:minmax(0,1fr) auto 92px 74px;gap:12px;align-items:center;border:1px solid var(--line);border-radius:11px;padding:11px 13px;background:#f8fafc;color:var(--ink)}} .job-item:hover{{border-color:#a9b8d8;text-decoration:none}} .job-item .metric{{text-align:center}} .job-item .metric b{{display:block;font-size:18px}} .job-item .metric span{{font-size:12px;color:var(--muted)}}
pre{{white-space:pre-wrap;word-break:break-word;background:#0f172a;color:#e2e8f0;padding:14px;border-radius:11px;overflow:auto;max-height:560px;font:12px/1.6 ui-monospace,SFMono-Regular,Consolas,monospace}}
.notice{{background:#eff6ff;border:1px solid #bfdbfe;color:#1e3a8a;border-radius:11px;padding:11px 13px;margin:12px 0}} .notice.warn{{background:#fffbeb;border-color:#fde68a;color:#92400e}} .notice.bad{{background:#fef2f2;border-color:#fecaca;color:#991b1b}}
.kv{{display:grid;grid-template-columns:150px 1fr;gap:5px 12px}} .kv b{{color:var(--muted);font-size:13px}}
.empty{{padding:32px 12px;text-align:center;color:var(--muted)}}
.footer{{color:var(--muted);font-size:12px;margin-top:30px;text-align:center}}
a:focus-visible,button:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible{{outline:3px solid #f59e0b;outline-offset:2px}}
@media(max-width:820px){{.grid{{grid-template-columns:repeat(2,minmax(0,1fr))}} .hero{{display:block}} .site-header .wrap{{gap:10px}}}}
@media(max-width:520px){{.grid{{grid-template-columns:1fr}} .wrap{{padding:18px 14px 36px}} .card{{padding:15px;border-radius:13px}} .hero h1{{font-size:24px}} th,td{{padding:8px 5px}} .kv{{grid-template-columns:1fr}} .run-item{{grid-template-columns:1fr 1fr;gap:4px 10px}} .run-item .run-job{{grid-column:1 / -1}} .run-item .run-time{{grid-column:1 / -1;font-size:12px}} .job-item{{grid-template-columns:minmax(0,1fr) auto;gap:8px 12px}} .job-item .metric{{text-align:left}} .job-item .metric b{{display:inline;font-size:15px;margin-right:4px}} .job-item .metric span{{font-size:12px}}}}
</style></head><body>
<header class="site-header"><div class="wrap"><div class="brand">Agent Relay <small>多智能体交接</small></div><nav class="nav">{links}</nav></div></header>
<main class="wrap">{body}<div class="footer">{esc(domain.TITLE)} v{esc(domain.VERSION)} · 本地 SQLite · 未连接真实业务系统</div></main>
</body></html>'''


def job_rows(jobs: list[dict[str, Any]]) -> str:
    if not jobs:
        return '<div class="empty">还没有接力任务。先建立一个目标。</div>'
    items = []
    for item in jobs:
        result = item["result"]
        items.append(
            f'<a class="job-item" href="/jobs/{esc(item["id"])}"><div><b>{esc(result.get("goal", item["id"]))}</b>'
            f'<div class="small muted">{esc(item["id"])} · {esc(item["created_at"])}</div></div>'
            f'{badge(result.get("status", "partial"))}'
            f'<div class="metric"><b>{int(result.get("coverage", 0) * 100)}%</b><span>覆盖率</span></div>'
            f'<div class="metric"><b>{esc(len(result.get("handoffs", [])))}</b><span>交接</span></div></a>'
        )
    return f'<div class="job-list">{"".join(items)}</div>'


def capability_label(key: str) -> str:
    if key == "plan":
        return "模型规划路由"
    return next((item["label"] for item in domain.CAPABILITIES if item["key"] == key), key)


def workbench_page() -> str:
    jobs = STORE.list(domain.KIND) if STORE else []
    counts = STORE.counts() if STORE else {"jobs": 0, "merged": 0, "partial": 0, "drafts": 0}
    body = f'''
<section class="hero"><div><h1>把一次多智能体协作说清楚</h1>
<p>{esc(domain.TAGLINE)} 工作台显示当前路由、交接和结果覆盖率；核心路由由模型规划，本地规则只保留明确草稿，不替你执行任务。</p></div>
<a class="btn" href="/jobs/new">新建接力任务</a></section>
<div class="grid">
<div class="stat"><b>{counts["jobs"]}</b><span>接力任务</span></div>
<div class="stat"><b>{counts["merged"]}</b><span>已合并</span></div>
<div class="stat"><b>{counts.get("drafts", 0)}</b><span>待模型规划</span></div>
<div class="stat"><b>{counts["partial"]}</b><span>待补齐</span></div>
</div>
<div class="card"><h2>最近任务</h2>{job_rows(jobs[:12])}</div>
<div class="card"><h2>四项能力如何落地</h2>
<div class="grid">
<div class="stat"><b>判断</b><span>路由是否可执行：未分配、冲突、覆盖率。</span></div>
<div class="stat"><b>解释</b><span>角色链、任务最多的角色、交接风险。</span></div>
<div class="stat"><b>生成</b><span>交接说明、验收清单和下游输入。</span></div>
<div class="stat"><b>观察</b><span>把任务回填结果重算为覆盖率证据。</span></div>
</div></div>'''
    return layout("工作台", body, "workbench")


def new_page() -> str:
    fields = "".join(
        render_field(field, domain.DEFAULT_ROLES if field["name"] == "roles" else domain.DEFAULT_TASKS if field["name"] == "tasks" else "")
        for field in domain.FIELDS
    )
    body = f'''<section class="hero"><div><h1>新建接力任务</h1><p>角色声明技能，任务声明所需技能；保存后由模型读取任务快照并规划唯一的角色负责人与交接链。未配置模型时只保存为明确草稿。</p></div></section>
<div class="card"><form method="post" action="/jobs/create">{fields}<div class="btn-row"><button class="btn" type="submit">创建并进入模型规划</button><a class="btn ghost" href="/">取消</a></div></form></div>
<div class="notice">格式示例：<code>researcher: search,read</code>；<code>收集资料 | search</code>。本地规则只生成草稿并标注，不把草稿当成已完成的模型路由。</div>'''
    return layout("新建接力", body, "new")


def role_lanes(result: dict[str, Any]) -> str:
    lanes = []
    for role, skills in result["roles"].items():
        tasks = [item for item in result["assignments"] if item["owner"] == role]
        chips = "".join(f'<span class="task">{esc(item["task"])} · {esc(item["skill"])}</span>' for item in tasks)
        lanes.append(
            f'<div class="lane"><h4>{esc(role)}</h4><div class="small muted">技能：{esc("、".join(skills))}</div><div>{chips or "<span class=small>暂无任务</span>"}</div></div>'
        )
    if result["unassigned"]:
        chips = "".join(
            f'<span class="task">{esc(item["task"])} · {esc(item["skill"])}</span>' for item in result["unassigned"]
        )
        lanes.append(f'<div class="lane" style="border-color:#fca5a5"><h4>未分配</h4><div>{chips}</div></div>')
    return "".join(lanes)


def handoff_list(result: dict[str, Any]) -> str:
    if not result["handoffs"]:
        return '<div class="empty">没有跨角色交接。</div>'
    return "".join(
        f'<div class="handoff"><div class="handoff-no">{esc(item["sequence"])}</div>'
        f'<div><b>{esc(item["from"])} → {esc(item["to"])}</b>'
        f'<div class="small muted">上游：{esc(item["after"])}；下游：{esc(item["task"])}（{esc(item["skill"])}）</div></div></div>'
        for item in result["handoffs"]
    )


def checks_list(result: dict[str, Any]) -> str:
    return "".join(
        f'<div class="check check-{esc(item["status"])}"><b>{esc(item["label"])}</b> '
        f'<span class="small muted">{esc(item["detail"])}</span></div>'
        for item in result.get("checks", [])
    )


def run_rows(runs: list[dict[str, Any]], show_job: bool = False) -> str:
    if not runs:
        return '<div class="empty">还没有 AI 运行记录。</div>'
    items = []
    for run in runs:
        label = capability_label(run["capability"])
        job = f'<a class="run-job" href="/jobs/{esc(run["job_id"])}">任务 {esc(run["job_id"])}</a>' if show_job else ""
        items.append(
            f'<div class="run-item"><b><a href="/ai/runs/{esc(run["id"])}">{esc(label)}</a></b>'
            f'<span>{esc(run["provider"])} · {esc(run["model"] or "本地规则")}</span>'
            f'<span class="run-time">{esc(run["created_at"])}</span>{job}</div>'
        )
    return f'<div class="run-list">{"".join(items)}</div>'


def job_page(job: dict[str, Any]) -> str:
    result = job["result"]
    assignments = result["assignments"]
    draft = result.get("status") == "draft"
    prefilled = "\n".join(f'{item["task"]}={result.get("merged", {}).get(item["task"], "")}' for item in assignments)
    plan_source = result.get("plan_source", "local-draft")
    source_notice = {
        "model": "核心路由由模型规划，负责人和交接链已经按角色/技能校验。",
        "manual": "核心路由是手工确认的本地规则结果，不是模型规划；导出会保留 manual 标记。",
        "local-draft": "当前只是本地规则草稿。配置 BYOK 后执行模型规划，或显式确认手工路由，才能合并结果。",
    }.get(plan_source, "未知路由来源。")
    if draft:
        plan_card = f'''<div class="notice bad">{esc(source_notice)}</div>
<div class="btn-row"><form method="post" action="/ai/{esc(job["id"])}/plan"><button class="btn" type="submit">模型规划路由</button></form>
<form method="post" action="/jobs/{esc(job["id"])}/manual"><button class="btn secondary" type="submit">显式确认手工路由</button></form></div>'''
        capabilities = ""
        observe_form = ""
    else:
        plan_card = f'<div class="notice {"warn" if plan_source == "manual" else ""}">{esc(source_notice)}</div>'
        capabilities = "".join(
            f'<form method="post" action="/ai/{esc(job["id"])}/{esc(item["key"])}" style="display:inline">'
            f'<button class="btn {"secondary" if item["key"] == "observe" else ""}" type="submit">{esc(item["label"])}</button></form>'
            for item in domain.CAPABILITIES
        )
        observe_form = (
            f'<form method="post" action="/ai/{esc(job["id"])}/observe">'
            f'<label for="observe-output">观察：粘贴任务回填（每行 任务=结果）'
            f'<textarea id="observe-output" name="output" rows="5" placeholder="收集竞品资料=已收集 4 家"></textarea>'
            f'<small>本地规则只识别已知任务名；未知任务、缺失任务和空结果不会被算作已覆盖。</small></label>'
            f'<button class="btn secondary" type="submit">观察并重算覆盖率</button></form>'
        )
    runs = STORE.list_runs(job["id"], limit=8) if STORE else []
    merge_card = (
        '<div class="notice warn">先完成模型规划或显式确认手工路由，再合并任务结果。</div>'
        if draft
        else f'''<form method="post" action="/jobs/{esc(job["id"])}/act"><input type="hidden" name="action" value="merge">
<label for="merge-note">每行 <code>任务=结果</code><textarea id="merge-note" name="note" rows="7">{esc(prefilled)}</textarea></label>
<button class="btn" type="submit">合并并重算覆盖率</button></form>
{f'<div class="notice bad">未知任务：{esc("、".join(result.get("unknown_results", [])))}</div>' if result.get("unknown_results") else ""}'''
    )
    body = f'''<section class="hero"><div><h1>{esc(result["goal"])}</h1>
<div class="row">{badge(result.get("status", "partial"))}<span class="small muted">任务 {esc(job["id"])} · 创建于 {esc(job["created_at"])} · 规划来源 {esc(plan_source)}</span></div></div>
<div class="btn-row"><a class="btn ghost" href="/">返回工作台</a><a class="btn ghost" href="/jobs/{esc(job["id"])}/export">导出 JSON</a></div></section>
<div class="card"><h2>核心路由</h2>{plan_card}</div>
<div class="grid">
<div class="stat"><b>{esc(result.get("metrics", {}).get("roles", 0))}</b><span>角色</span></div>
<div class="stat"><b>{esc(result.get("metrics", {}).get("assigned", 0))}/{esc(result.get("metrics", {}).get("tasks", 0))}</b><span>已分配任务</span></div>
<div class="stat"><b>{esc(len(result.get("handoffs", [])))}</b><span>跨角色交接</span></div>
<div class="stat"><b>{int(result.get("coverage", 0) * 100)}%</b><span>结果覆盖率</span></div>
</div>
<div class="card"><h2>角色泳道</h2>{role_lanes(result)}</div>
<div class="card"><h2>交接链</h2>{handoff_list(result)}</div>
<div class="card"><h2>发布前检查</h2>{checks_list(result)}
<div class="notice {"warn" if result.get("status") != "merged" else ""}">{esc("当前已合并，可以进入执行评审。" if result.get("status") == "merged" else "当前状态是“" + str(domain.STATUS_LABEL.get(result.get("status"), result.get("status"))) + "”。只有模型规划完成、覆盖率到 100% 且缺口处理完毕，才适合进入执行评审。")}</div></div>
<div class="card"><h2>合并任务结果</h2>{merge_card}</div>
<div class="card"><h2>AI 能力</h2>
<p class="muted small">核心路由先由模型规划；判断、解释、生成、观察在正式路由上运行。每一步都展示完整消息并单独确认，确认前不联网。</p>
<div class="btn-row">{capabilities}</div>
<h3>观察回填</h3>{observe_form or '<p class="muted small">完成正式路由后可用。</p>'}
<h3>最近运行</h3>{run_rows(runs)}</div>'''
    return layout(result["goal"], body, "workbench")


def settings_page(error: str = "", saved: bool = False) -> str:
    settings = STORE.get_settings() if STORE else {"mode": "local"}
    key_status = "已保存 Key（只显示指纹）" if settings.get("api_key_saved") else "未保存 Key"
    body = f'''<section class="hero"><div><h1>模型设置</h1><p>核心路由规划只通过 BYOK 模型完成；本地模式不发请求，只生成明确标注的草稿。BYOK 使用 OpenAI 兼容端点，按最多 4 步逐次展示并确认，Key 由服务端加密保存，页面不返回明文。</p></div></section>
{f'<div class="notice bad">{esc(error)}</div>' if error else ""}
{'<div class="notice">设置已保存。</div>' if saved else ""}
<div class="card"><form method="post" action="/ai/settings">
<label for="mode">模式<select id="mode" name="mode"><option value="byok"{" selected" if settings["mode"] == "byok" else ""}>BYOK 模型（核心路由）</option><option value="local"{" selected" if settings["mode"] == "local" else ""}>本地草稿（非模型）</option></select></label>
<label for="base_url">模型端点<input id="base_url" name="base_url" value="{esc(settings["base_url"])}" placeholder="https://api.openai.com/v1"></label>
<label for="model_name">模型名<input id="model_name" name="model_name" value="{esc(settings["model_name"])}" placeholder="gpt-4o-mini"></label>
<label for="api_key">API Key<input id="api_key" name="api_key" type="password" autocomplete="new-password" placeholder="{esc(key_status)}"><small>{esc(key_status)}；留空表示保留已保存 Key。</small></label>
<div class="row"><label for="timeout_seconds">超时秒数<input id="timeout_seconds" name="timeout_seconds" type="number" min="1" max="60" value="{esc(settings["timeout_seconds"])}"></label>
<label for="max_output_tokens">最大输出 tokens<input id="max_output_tokens" name="max_output_tokens" type="number" min="64" max="4000" value="{esc(settings["max_output_tokens"])}"></label>
<label for="daily_limit">每日请求上限<input id="daily_limit" name="daily_limit" type="number" min="1" max="200" value="{esc(settings["daily_limit"])}"></label></div>
<label class="row"><input type="checkbox" name="clear_key" value="1" style="width:auto;margin:0"> 清除已保存 Key</label>
<div class="btn-row"><button class="btn" type="submit">保存设置</button><a class="btn ghost" href="/ai/settings">重置显示</a></div></form></div>
<div class="card"><h2>安全边界</h2><div class="kv"><b>当前模式</b><span>{esc(settings["mode"])}</span><b>Key 状态</b><span>{esc(key_status)}</span><b>配置指纹</b><span>{esc(STORE.config_digest()[:16] if STORE else "")}</span><b>今日已发送</b><span>{esc(STORE.remote_attempts_today() if STORE else 0)} / {esc(settings["daily_limit"])}</span></div>
<div class="notice warn">这是本地单机工作台；没有真实多租户、完整权限、后台驻留调度或真实业务系统连接。模型输出经本机结构校验，不等于业务验收。</div></div>'''
    return layout("模型设置", body, "settings")


def pending_page(pending: dict[str, Any]) -> str:
    label = capability_label(pending["capability"])
    message = json.dumps(pending["messages"], ensure_ascii=False, indent=2)
    request = pending["request_json"]
    config = pending["config_snapshot"]
    job_goal = pending["job_snapshot"].get("goal", pending["job_id"])
    traces = pending.get("trace") or []
    trace_html = "".join(
        f'<div class="trace"><b>第 {esc(item["step"] + 1)} 步 · {esc(item["tool"])}</b>'
        f'<div class="small muted">摘要：<code>{esc(item["result"].get("digest", "")[:24])}</code>'
        f' · {esc(item["result"].get("chars", ""))} 字符</div></div>'
        for item in traces
    ) or '<p class="muted small">尚未执行工具。</p>'
    next_step = int(pending.get("step", 0)) + 1
    body = f'''<section class="hero"><div><h1>确认「{esc(label)}」第 {next_step}/4 步外发</h1><p>{esc(pending["preview"])}</p></div></section>
<div class="card"><div class="kv"><b>任务</b><span><a href="/jobs/{esc(pending["job_id"])}">{esc(job_goal)}</a></span><b>状态</b><span>{badge(pending["status"])}</span><b>步骤</b><span>{next_step} / 4</span><b>过期时间</b><span>{esc(pending["expires_at"])}</span><b>任务摘要</b><span><code>{esc(pending["job_digest"][:24])}…</code></span><b>配置摘要</b><span><code>{esc(pending["config_digest"][:24])}…</code></span><b>发送摘要</b><span><code>{esc(pending["send_digest"][:24])}…</code></span></div>
<div class="kv"><b>发送目的地</b><span><code>{esc(request.get("endpoint", ""))}</code></span><b>基础地址</b><span>{esc(request.get("base_url", ""))}</span><b>模型</b><span>{esc(request.get("model", ""))}</span><b>超时 / 最大输出</b><span>{esc(request.get("timeout", ""))} 秒 / {esc(request.get("max_tokens", ""))} tokens</span><b>配置代际</b><span>{esc(config.get("generation", 0))}</span></div>
<div class="notice warn">确认后只会向上述目的地发送这一步；模型只能选择已登记的只读工具。任务、配置、Key、请求目标或消息有任何变化，本确认会自动作废。</div>
<h3>已执行工具轨迹</h3>{trace_html}
<h3>本步完整消息</h3><pre>{esc(message)}</pre>
<div class="btn-row"><form method="post" action="/ai/pending/{esc(pending["id"])}/confirm"><button class="btn" type="submit">确认发送第 {next_step} 步</button></form><form method="post" action="/ai/pending/{esc(pending["id"])}/cancel"><button class="btn secondary" type="submit">取消</button></form><a class="btn ghost" href="/jobs/{esc(pending["job_id"])}">返回任务</a></div></div>'''
    return layout("确认外发", body, "workbench")


def run_page(run: dict[str, Any]) -> str:
    label = capability_label(run["capability"])
    output = json.dumps(run["output"], ensure_ascii=False, indent=2)
    input_text = json.dumps(run["input"], ensure_ascii=False, indent=2)
    meta = run["output"].get("_meta", {})
    traces = meta.get("tool_trace") or []
    trace_html = "".join(
        f'<div class="trace"><b>第 {esc(item.get("step", 0) + 1)} 步 · {esc(item.get("tool", ""))}</b>'
        f'<div class="small muted">摘要：<code>{esc(item.get("result", {}).get("digest", "")[:24])}</code>'
        f' · {esc(item.get("result", {}).get("chars", ""))} 字符</div></div>'
        for item in traces
    ) or '<p class="muted small">本运行没有调用工具。</p>'
    body = f'''<section class="hero"><div><h1>AI 运行 · {esc(label)}</h1><p class="muted">{esc(run["id"])} · {esc(run["created_at"])}</p></div><a class="btn ghost" href="/jobs/{esc(run["job_id"])}">返回任务</a></section>
<div class="card"><div class="kv"><b>来源</b><span>{esc(run["provider"])}</span><b>模型</b><span>{esc(run["model"] or "本地规则")}</span><b>输入 tokens</b><span>{esc(run["input_tokens"])}</span><b>输出 tokens</b><span>{esc(run["output_tokens"])}</span><b>延迟</b><span>{esc(run["latency_ms"])} ms</span></div>
<h3>只读工具轨迹</h3>{trace_html}
<h3>输出</h3><pre>{esc(output)}</pre><h3>输入</h3><pre>{esc(input_text)}</pre></div>'''
    return layout("AI 运行", body, "audit")


def audit_page() -> str:
    runs = STORE.list_runs(limit=100) if STORE else []
    body = f'''<section class="hero"><div><h1>AI 记录</h1><p>本地规则与 BYOK 运行统一留痕；不保存 API Key 明文。</p></div></section>
<div class="card">{run_rows(runs, show_job=True)}</div>'''
    return layout("AI 记录", body, "audit")


def error_page(message: str) -> str:
    body = f'<div class="card"><h1>输入无效</h1><div class="notice bad">{esc(message)}</div><a class="btn" href="/">返回工作台</a></div>'
    return layout("输入无效", body)


def export_payload(job: dict[str, Any]) -> dict[str, Any]:
    runs = STORE.list_runs(job["id"], limit=200) if STORE else []
    return {
        "product": domain.TITLE,
        "version": domain.VERSION,
        "job": job,
        "runs": runs,
        "plan_source": job["result"].get("plan_source", "local-draft"),
        "authoritative": bool(job["result"].get("authoritative")),
        "model_sent": any(run.get("provider") == "byok" for run in runs),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "AgentRelay/0.3"

    def _send(self, code: int, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code: int, payload: Any) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8")

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_form(self) -> dict[str, str]:
        length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
        raw = self.rfile.read(length).decode("utf-8")
        return {key: values[-1] for key, values in parse_qs(raw, keep_blank_values=True).items()}

    def do_GET(self) -> None:
        if STORE is None:
            return self._send(500, "store not initialized")
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, workbench_page())
        if path == "/jobs/new":
            return self._send(200, new_page())
        if path == "/ai/settings":
            return self._send(200, settings_page())
        if path == "/audit":
            return self._send(200, audit_page())
        if path == "/api/health":
            with STORE._db() as conn:
                version = conn.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()["version"]
            return self._json(200, {"ok": True, "version": domain.VERSION, "schema": int(version or 0)})
        if path == "/api/jobs":
            return self._json(200, {"jobs": STORE.list(domain.KIND, limit=200)})
        match = re.fullmatch(r"/api/jobs/([a-f0-9]{12})", path)
        if match:
            job = STORE.get(match.group(1))
            return self._json(200, job) if job else self._json(404, {"error": "not found"})
        match = re.fullmatch(r"/api/records", path)
        if match:
            return self._json(200, STORE.list(domain.KIND, limit=200))
        match = re.fullmatch(r"/jobs/([a-f0-9]{12})", path)
        if match:
            job = STORE.get(match.group(1))
            if job:
                return self._send(200, job_page(job))
        match = re.fullmatch(r"/jobs/([a-f0-9]{12})/export", path)
        if match:
            job = STORE.get(match.group(1))
            if job:
                data = json.dumps(export_payload(job), ensure_ascii=False, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="agent-relay-{job["id"]}.json"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        match = re.fullmatch(r"/ai/pending/([a-f0-9]{12})", path)
        if match:
            pending = STORE.get_pending(match.group(1))
            if pending:
                return self._send(200, pending_page(pending))
        match = re.fullmatch(r"/ai/runs/([a-f0-9]{12})", path)
        if match:
            run = STORE.get_run(match.group(1))
            if run:
                return self._send(200, run_page(run))
        return self._send(404, layout("未找到", '<div class="card"><h1>未找到</h1><p>页面或记录不存在。</p><a class="btn" href="/">返回</a></div>'))

    def do_POST(self) -> None:
        if STORE is None:
            return self._send(500, "store not initialized")
        path = urlparse(self.path).path
        form = self._read_form()
        try:
            if path == "/jobs/create":
                result = domain.create(form, existing=STORE.list(domain.KIND, limit=500))
                job = STORE.save(domain.KIND, form, result)
                settings = STORE.get_settings()
                if settings.get("mode") == "byok" and settings.get("api_key_saved"):
                    try:
                        outcome = ai_service().preview(job, "plan")
                    except ai.AIError:
                        return self._redirect(f"/jobs/{job['id']}")
                    return self._redirect(f"/ai/pending/{outcome['pending']['id']}")
                return self._redirect(f"/jobs/{job['id']}")
            match = re.fullmatch(r"/jobs/([a-f0-9]{12})/manual", path)
            if match:
                job = STORE.get(match.group(1))
                if not job:
                    raise ValueError("任务不存在")
                result = domain.manual_route(job["result"])
                STORE.update_result(job["id"], result)
                return self._redirect(f"/jobs/{job['id']}")
            match = re.fullmatch(r"/jobs/([a-f0-9]{12})/act", path)
            if match:
                job = STORE.get(match.group(1))
                if not job:
                    raise ValueError("任务不存在")
                action = form.get("action", "")
                result = domain.act(job, action, form)
                STORE.update_result(job["id"], result)
                return self._redirect(f"/jobs/{job['id']}")
            match = re.fullmatch(r"/ai/([a-f0-9]{12})/(plan|judge|explain|generate|observe)", path)
            if match:
                job = STORE.get(match.group(1))
                if not job:
                    raise ValueError("任务不存在")
                outcome = ai_service().preview(job, match.group(2), {"output": form.get("output", "")})
                if outcome["kind"] == "run":
                    return self._redirect(f"/jobs/{job['id']}?run={outcome['run']['id']}")
                return self._redirect(f"/ai/pending/{outcome['pending']['id']}")
            match = re.fullmatch(r"/ai/pending/([a-f0-9]{12})/confirm", path)
            if match:
                pending = STORE.get_pending(match.group(1))
                if not pending:
                    raise ValueError("待确认请求不存在")
                job = STORE.get(pending["job_id"])
                if not job:
                    raise ValueError("任务不存在")
                outcome = ai_service().confirm(pending)
                if outcome["kind"] == "pending":
                    return self._redirect(f"/ai/pending/{outcome['pending']['id']}")
                return self._redirect(f"/jobs/{job['id']}?run={outcome['run']['id']}")
            match = re.fullmatch(r"/ai/pending/([a-f0-9]{12})/cancel", path)
            if match:
                pending = STORE.get_pending(match.group(1))
                if not pending:
                    raise ValueError("待确认请求不存在")
                STORE.cancel_pending(pending["id"], pending["job_id"])
                return self._redirect(f"/jobs/{pending['job_id']}")
            if path == "/ai/settings":
                STORE.save_settings(
                    form,
                    api_key=form.get("api_key", ""),
                    clear_key=form.get("clear_key") == "1",
                )
                return self._redirect("/ai/settings?saved=1")
        except (ValueError, ai.AIError) as exc:
            return self._send(400, error_page(str(exc)))
        return self._send(404, layout("未找到", '<div class="card">路径不存在。</div>'))

    def log_message(self, fmt: str, *args: Any) -> None:
        return


def main(argv: list[str] | None = None) -> None:
    global STORE
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default=None)
    args = parser.parse_args(argv)
    STORE = Store(args.db)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"{domain.TITLE} running at http://127.0.0.1:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
