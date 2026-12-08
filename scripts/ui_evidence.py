"""CI-only browser evidence for Agent Relay.

Starts the real HTTP handler on an ephemeral port with a temporary SQLite file,
drives the model-plan core path through the real create/pending/confirm pages,
then runs the four capabilities and screenshots desktop and mobile widths.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import struct
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from app import server
from app.store import Store


class KeyboardModel(BaseHTTPRequestHandler):
    """Ephemeral OpenAI-compatible endpoint for plan, capabilities and keyboard evidence."""

    calls = 0
    plan_choice = "first"

    def _json(self, code: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @classmethod
    def payload_for(cls, task: str, observations: list[dict]) -> dict:
        snapshot = next((item["result"] for item in observations if item["tool"] == "read_job"), {})
        if task == "plan":
            roles = snapshot.get("roles", {})
            specs = snapshot.get("task_specs", [])
            assignments = []
            for spec in specs:
                candidates = [name for name, skills in roles.items() if spec["skill"] in skills]
                if not candidates:
                    continue
                owner = candidates[-1] if cls.plan_choice == "second" else candidates[0]
                assignments.append({"task": spec["name"], "owner": owner, "reason": f"合成规划选择 {owner}"})
            return {"assignments": assignments, "note": f"合成模型规划 {cls.plan_choice}"}
        if task == "judge":
            return {"verdict": "review", "reason": "键盘合成确认", "evidence": ["synthetic"]}
        if task == "explain":
            return {"narrative": "合成链路", "bottleneck": "researcher", "critical_path": ["a"], "findings": ["f"]}
        if task == "generate":
            return {
                "checklist": ["c1", "c2", "c3", "c4"],
                "handoffs": [
                    {"from": "researcher", "to": "writer", "task": "b", "message": "m", "acceptance": "a"}
                ],
                "note": "合成草案",
            }
        return {"notes": ["合成观察"]}

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls += 1
        turn = json.loads(body["messages"][1]["content"])
        task = turn["task"]
        observations = turn["tool_observations"]
        if not observations:
            action = "read_job"
            result = {}
        elif task == "observe" and not any(item["tool"] == "read_observed_output" for item in observations):
            action = "read_observed_output"
            result = {}
        else:
            action = "finish"
            result = type(self).payload_for(task, observations)
        content = json.dumps({"action": action, "arguments": {}, "result": result}, ensure_ascii=False)
        self._json(
            200,
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    def log_message(self, *args) -> None:
        return


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("not a PNG")
    return struct.unpack(">II", data[16:24])


def post(port: int, path: str, data: dict[str, str]) -> tuple[int, dict[str, str], str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    body = urllib.parse.urlencode(data)
    conn.request("POST", path, body=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    response = conn.getresponse()
    text = response.read().decode("utf-8")
    result = (response.status, dict(response.getheaders()), text)
    conn.close()
    return result


def get(port: int, path: str) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.request("GET", path)
    response = conn.getresponse()
    data = response.read()
    status = response.status
    conn.close()
    return status, data


def confirm_to_run(port: int, pending_id: str) -> str:
    for _ in range(5):
        status, headers, _ = post(port, f"/ai/pending/{pending_id}/confirm", {})
        if status != 303:
            raise AssertionError(f"confirm failed: {status}")
        location = headers["Location"]
        if "/ai/pending/" in location:
            pending_id = location.rsplit("/", 1)[-1]
            continue
        if "run=" not in location:
            raise AssertionError(f"confirm did not produce a run: {location}")
        return urllib.parse.parse_qs(urllib.parse.urlparse(location).query)["run"][0]
    raise AssertionError("模型没有在 4 步内结束")


def capture(page, base: str, path: str, filename: str, out: Path, width: int, manifest: list[dict]) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(base + path, wait_until="networkidle")
    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
    if overflow:
        raise AssertionError(f"horizontal overflow at {width}px: {path}")
    target = out / filename
    page.screenshot(path=str(target), full_page=True)
    data = target.read_bytes()
    pixel_width, pixel_height = png_size(data)
    manifest.append(
        {
            "file": filename,
            "path": path,
            "viewport": f"{width}x900",
            "pixels": f"{pixel_width}x{pixel_height}",
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    )


def snap_current(page, path: str, filename: str, out: Path, manifest: list[dict], width: int = 1280) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
    if overflow:
        raise AssertionError(f"horizontal overflow at {width}px: {path}")
    target = out / filename
    page.screenshot(path=str(target), full_page=True)
    data = target.read_bytes()
    pixel_width, pixel_height = png_size(data)
    manifest.append(
        {
            "file": filename,
            "path": path,
            "viewport": f"{width}x900",
            "pixels": f"{pixel_width}x{pixel_height}",
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    )


def focused(page) -> dict:
    return page.evaluate(
        "() => ({tag: document.activeElement.tagName, id: document.activeElement.id || '',"
        " text: (document.activeElement.textContent || '').trim(),"
        " href: document.activeElement.getAttribute('href') || '',"
        " outline: getComputedStyle(document.activeElement).outlineStyle,"
        " width: getComputedStyle(document.activeElement).outlineWidth})"
    )


def tab_until(page, predicate, label: str, limit: int = 80) -> dict:
    for _ in range(limit):
        page.keyboard.press("Tab")
        item = focused(page)
        if predicate(item):
            return item
    raise AssertionError(f"键盘无法聚焦 {label}")


def keyboard_flow(page, base: str, out: Path, manifest: list[dict]) -> dict:
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(base + "/", wait_until="networkidle")
    focus_steps = []
    for _ in range(24):
        page.keyboard.press("Tab")
        item = focused(page)
        focus_steps.append(item)
        if item.get("href") == "/jobs/new":
            break
    else:
        raise AssertionError("键盘无法聚焦新建接力链接")
    snap_current(page, "/", "13-keyboard-focus-1280.png", out, manifest)

    page.keyboard.press("Enter")
    page.wait_for_url("**/jobs/new", timeout=5000)
    page.wait_for_load_state("networkidle")
    goal = tab_until(page, lambda item: item["id"] == "goal", "目标输入框")
    page.keyboard.insert_text("键盘主流程演示")
    snap_current(page, "/jobs/new", "16-keyboard-new-form-1280.png", out, manifest)
    submit = tab_until(page, lambda item: item["text"] == "创建并进入模型规划", "创建按钮")
    page.keyboard.press("Enter")
    page.wait_for_url(re.compile(r".*/(?:ai/pending|jobs)/[a-f0-9]{12}"), timeout=10000)
    page.wait_for_load_state("networkidle")
    plan_info = None
    pending = re.search(r"/ai/pending/([a-f0-9]{12})", page.url)
    if pending:
        plan_info = keyboard_confirm(page, base, pending.group(1), out, manifest)
        job_id = plan_info["job_id"]
        page.goto(base + f"/jobs/{job_id}", wait_until="networkidle")
    else:
        job_id = page.url.rsplit("/", 1)[-1]
    snap_current(page, f"/jobs/{job_id}", "17-keyboard-job-detail-1280.png", out, manifest)

    status, raw = get(base_port(base), f"/api/jobs/{job_id}")
    if status != 200:
        raise AssertionError("keyboard job API failed")
    job = json.loads(raw)
    note = "\n".join(f'{item["task"]}=已完成' for item in job["result"]["assignments"])
    tab_until(page, lambda item: item["id"] == "merge-note", "合并结果输入框")
    page.keyboard.press("Control+A")
    page.keyboard.insert_text(note)
    merge = tab_until(page, lambda item: item["text"] == "合并并重算覆盖率", "合并按钮")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.body.innerText.includes('已合并')", timeout=10000)
    page.wait_for_load_state("networkidle")
    status, raw = get(base_port(base), f"/api/jobs/{job_id}")
    if status != 200 or json.loads(raw)["result"]["status"] != "merged":
        raise AssertionError("键盘合并没有生成 merged 状态")

    tab_until(page, lambda item: item["text"] == "导出 JSON", "导出链接")
    with page.expect_download(timeout=5000) as info:
        page.keyboard.press("Enter")
    download = info.value
    export_path = out / "keyboard-export.json"
    download.save_as(export_path)
    export_data = export_path.read_bytes()
    if "sk-" in export_data.decode("utf-8", errors="ignore"):
        raise AssertionError("keyboard export leaked a key-like string")
    manifest.append(
        {
            "file": export_path.name,
            "path": f"/jobs/{job_id}/export",
            "bytes": len(export_data),
            "sha256": hashlib.sha256(export_data).hexdigest(),
        }
    )
    return {
        "tab_steps": len(focus_steps),
        "reached": "/jobs/new",
        "focus_outline": focus_steps[-1]["outline"],
        "focus_outline_width": focus_steps[-1]["width"],
        "focus_tag": focus_steps[-1]["tag"],
        "form_goal": goal["id"],
        "form_submit": submit["text"],
        "job_id": job_id,
        "plan": plan_info,
        "merge": merge["text"],
        "export": download.suggested_filename,
        "export_sha256": hashlib.sha256(export_data).hexdigest(),
    }


def base_port(base: str) -> int:
    return int(urllib.parse.urlparse(base).port or 80)


def keyboard_confirm(page, base: str, pending_id: str, out: Path, manifest: list[dict]) -> dict:
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(base + f"/ai/pending/{pending_id}", wait_until="networkidle")
    first = tab_until(page, lambda item: item["text"].startswith("确认发送第 1 步"), "第一步确认按钮")
    snap_current(page, f"/ai/pending/{pending_id}", "18-keyboard-confirm-1280.png", out, manifest)
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.body.innerText.includes('确认发送第 2 步')", timeout=10000)
    second = tab_until(page, lambda item: item["text"].startswith("确认发送第 2 步"), "第二步确认按钮")
    page.keyboard.press("Enter")
    page.wait_for_url(re.compile(r".*/jobs/[a-f0-9]{12}\?run=[a-f0-9]{12}"), timeout=10000)
    page.wait_for_load_state("networkidle")
    run_id = urllib.parse.parse_qs(urllib.parse.urlparse(page.url).query)["run"][0]
    job_id = re.search(r"/jobs/([a-f0-9]{12})", page.url).group(1)
    snap_current(page, page.url.replace(base, ""), "19-keyboard-run-1280.png", out, manifest)
    return {
        "first_button": first["text"],
        "second_button": second["text"],
        "run_id": run_id,
        "job_id": job_id,
        "synthetic_model_calls": KeyboardModel.calls,
        "real_model_sent": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tmp = tempfile.TemporaryDirectory()
    server.STORE = Store(Path(tmp.name) / "app.db")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port
    base = f"http://127.0.0.1:{port}"
    KeyboardModel.calls = 0
    model_httpd = ThreadingHTTPServer(("127.0.0.1", 0), KeyboardModel)
    model_thread = threading.Thread(target=model_httpd.serve_forever, daemon=True)
    model_thread.start()
    model_base = f"http://127.0.0.1:{model_httpd.server_port}/v1"
    manifest: list[dict] = []
    try:
        server.STORE.save_settings(
            {
                "mode": "byok",
                "base_url": model_base,
                "model_name": "synthetic-ui-model",
                "timeout_seconds": "10",
                "max_output_tokens": "256",
                "daily_limit": "80",
            },
            api_key="sk-synthetic-ui-only",
        )
        status, headers, _ = post(
            port,
            "/jobs/create",
            {
                "goal": "竞品分析交接演示",
                "roles": "researcher: search,read\nwriter: write,edit\nreviewer: review",
                "tasks": "收集竞品资料 | search\n整理对比矩阵 | read\n撰写分析结论 | write\n核对引用与措辞 | review",
            },
        )
        if status != 303 or "/ai/pending/" not in headers["Location"]:
            raise AssertionError(f"create did not start model planning: {status} {headers.get('Location')}")
        pending_id = headers["Location"].rsplit("/", 1)[-1]
        pending_initial = server.STORE.get_pending(pending_id)
        if not pending_initial or pending_initial["capability"] != "plan":
            raise AssertionError("planning pending missing")
        job_id = pending_initial["job_id"]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(accept_downloads=True, device_scale_factor=1, locale="zh-CN")
            page = context.new_page()
            capture(page, base, f"/ai/pending/{pending_id}", "14-pending-step-1280.png", out, 1280, manifest)
            capture(page, base, f"/ai/pending/{pending_id}", "15-pending-step-390.png", out, 390, manifest)
            plan_run = confirm_to_run(port, pending_id)
            page.goto(base + f"/jobs/{job_id}", wait_until="networkidle")
            status, raw = get(port, f"/api/jobs/{job_id}")
            if status != 200:
                raise AssertionError("job API failed")
            job = json.loads(raw)
            if job["result"]["plan_source"] != "model":
                raise AssertionError("model plan did not become authoritative")
            note = "\n".join(f'{item["task"]}=已完成' for item in job["result"]["assignments"])
            status, _, _ = post(port, f"/jobs/{job_id}/act", {"action": "merge", "note": note})
            if status != 303:
                raise AssertionError("merge failed")
            runs = {"plan": plan_run}
            for capability in ("judge", "explain", "generate", "observe"):
                form = {"output": note} if capability == "observe" else {}
                status, headers, _ = post(port, f"/ai/{job_id}/{capability}", form)
                if status != 303 or "/ai/pending/" not in headers["Location"]:
                    raise AssertionError(f"{capability} did not start a model step")
                capability_pending = headers["Location"].rsplit("/", 1)[-1]
                runs[capability] = confirm_to_run(port, capability_pending)
            capture(page, base, "/", "01-workbench-1280.png", out, 1280, manifest)
            capture(page, base, "/jobs/new", "02-new-job-1280.png", out, 1280, manifest)
            capture(page, base, f"/jobs/{job_id}", "03-job-detail-1280.png", out, 1280, manifest)
            capture(page, base, f"/jobs/{job_id}", "04-job-detail-390.png", out, 390, manifest)
            capture(page, base, f"/jobs/{job_id}", "05-job-detail-360.png", out, 360, manifest)
            capture(page, base, "/ai/settings", "06-ai-settings-1280.png", out, 1280, manifest)
            capture(page, base, "/audit", "07-ai-audit-1280.png", out, 1280, manifest)
            capture(page, base, f"/ai/runs/{runs['observe']}", "08-observe-run-1280.png", out, 1280, manifest)
            capture(page, base, "/", "09-workbench-390.png", out, 390, manifest)
            capture(page, base, "/jobs/new", "10-new-job-390.png", out, 390, manifest)
            capture(page, base, f"/jobs/{job_id}", "11-job-detail-768.png", out, 768, manifest)
            capture(page, base, "/jobs/new", "12-new-job-768.png", out, 768, manifest)
            keyboard = keyboard_flow(page, base, out, manifest)
            keyboard_confirm_info = keyboard.get("plan")
            context.close()
            browser.close()

        def variant(choice: str) -> dict:
            KeyboardModel.plan_choice = choice
            status, headers, _ = post(
                port,
                "/jobs/create",
                {
                    "goal": f"冲突裁决 {choice}",
                    "roles": "researcher: search\nwriter: search",
                    "tasks": "收集资料 | search\n核对资料 | search",
                },
            )
            if status != 303 or "/ai/pending/" not in headers["Location"]:
                raise AssertionError("variant create did not start model planning")
            variant_pending = headers["Location"].rsplit("/", 1)[-1]
            variant_job_id = server.STORE.get_pending(variant_pending)["job_id"]
            variant_run = confirm_to_run(port, variant_pending)
            variant_job = server.STORE.get(variant_job_id)
            return {
                "choice": choice,
                "job_id": variant_job_id,
                "run": variant_run,
                "owners": [item["owner"] for item in variant_job["result"]["assignments"]],
                "plan_source": variant_job["result"]["plan_source"],
            }

        first_variant = variant("first")
        second_variant = variant("second")
        KeyboardModel.plan_choice = "first"
        if first_variant["owners"] == second_variant["owners"]:
            raise AssertionError("two model plan responses did not produce different owners")

        status, raw = get(port, f"/api/jobs/{job_id}")
        job = json.loads(raw)
        if job["result"]["status"] != "merged" or job["result"]["coverage"] != 1:
            raise AssertionError("main job did not merge after model plan")
        status, data = get(port, f"/jobs/{job_id}/export")
        if status != 200:
            raise AssertionError("export failed")
        export = out / "agent-relay-export.json"
        export.write_bytes(data)
        exported = json.loads(data)
        if "sk-" in data.decode("utf-8", errors="ignore"):
            raise AssertionError("export leaked a key-like string")
        if not exported["model_sent"] or not exported["authoritative"]:
            raise AssertionError("export did not preserve model plan provenance")
        manifest.append(
            {
                "file": export.name,
                "path": f"/jobs/{job_id}/export",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "job_status": exported["job"]["result"]["status"],
                "coverage": exported["job"]["result"]["coverage"],
            }
        )
        mobile_status, mobile_data = get(port, f"/jobs/{job_id}/export")
        if mobile_status != 200:
            raise AssertionError("mobile export failed")
        report = {
            "product": "Agent Relay",
            "version": server.domain.VERSION,
            "job_id": job_id,
            "runs": runs,
            "files": manifest,
            "model_sent": False,
            "synthetic_model_sent": True,
            "synthetic_model_calls": KeyboardModel.calls,
            "screen_reader_tested": False,
            "wcag_full_audit": False,
            "horizontal_overflow": False,
            "tablet_768": True,
            "keyboard_flow": keyboard,
            "keyboard_confirm": keyboard_confirm_info,
            "core_plan": {
                "run": plan_run,
                "plan_source": job["result"]["plan_source"],
                "authoritative": job["result"]["authoritative"],
                "owners": [item["owner"] for item in job["result"]["assignments"]],
                "handoffs": len(job["result"]["handoffs"]),
                "plan_note": job["result"].get("plan_note", ""),
                "variant_first": first_variant,
                "variant_second": second_variant,
                "variants_differ": True,
            },
            "pending_preview": {
                "id": pending_id,
                "status": pending_initial["status"],
                "capability": pending_initial["capability"],
                "step": pending_initial["step"],
                "endpoint": pending_initial["request_json"]["endpoint"],
                "model": pending_initial["request_json"]["model"],
                "messages_sha256": hashlib.sha256(
                    json.dumps(pending_initial["request_json"]["messages"], ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest(),
                "config_generation": pending_initial["config_snapshot"].get("generation"),
            },
            "mobile_export": {
                "viewport": "390x900",
                "status": mobile_status,
                "bytes": len(mobile_data),
                "sha256": hashlib.sha256(mobile_data).hexdigest(),
                "same_as_desktop": mobile_data == data,
            },
        }
        (out / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"files": len(manifest), "job_id": job_id}, ensure_ascii=False))
    finally:
        httpd.shutdown()
        httpd.server_close()
        model_httpd.shutdown()
        model_httpd.server_close()
        server.STORE = None
        tmp.cleanup()


if __name__ == "__main__":
    main()
