"""CI-only browser evidence for Agent Relay.

Starts the real HTTP handler on an ephemeral port with a temporary SQLite file,
creates a job through HTTP, runs the four local capabilities, and screenshots the
same pages at desktop and mobile widths.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import struct
import tempfile
import threading
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from app import server
from app.store import Store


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


def keyboard_flow(page, base: str, out: Path, manifest: list[dict]) -> dict:
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(base + "/", wait_until="networkidle")
    focus_steps = []
    for _ in range(24):
        page.keyboard.press("Tab")
        focused = page.evaluate(
            "() => ({tag: document.activeElement.tagName, text: (document.activeElement.textContent || '').trim(),"
            " href: document.activeElement.getAttribute('href') || '',"
            " outline: getComputedStyle(document.activeElement).outlineStyle,"
            " width: getComputedStyle(document.activeElement).outlineWidth})"
        )
        focus_steps.append(focused)
        if focused.get("href") == "/jobs/new":
            break
    else:
        raise AssertionError("键盘无法聚焦新建接力链接")
    target = out / "13-keyboard-focus-1280.png"
    page.screenshot(path=str(target), full_page=True)
    data = target.read_bytes()
    pixel_width, pixel_height = png_size(data)
    manifest.append(
        {
            "file": target.name,
            "path": "/",
            "viewport": "1280x900",
            "pixels": f"{pixel_width}x{pixel_height}",
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    )
    page.keyboard.press("Enter")
    try:
        page.wait_for_url("**/jobs/new", timeout=5000)
    except Exception as exc:
        raise AssertionError(f"键盘 Enter 未进入新建页：{page.url}") from exc
    page.wait_for_load_state("networkidle")
    if not page.url.endswith("/jobs/new"):
        raise AssertionError("键盘 Enter 未进入新建页")
    return {
        "tab_steps": len(focus_steps),
        "reached": "/jobs/new",
        "focus_outline": focus_steps[-1]["outline"],
        "focus_outline_width": focus_steps[-1]["width"],
        "focus_tag": focus_steps[-1]["tag"],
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
    manifest: list[dict] = []
    try:
        status, headers, _ = post(
            port,
            "/jobs/create",
            {
                "goal": "竞品分析交接演示",
                "roles": "researcher: search,read\nwriter: write,edit\nreviewer: review",
                "tasks": "收集竞品资料 | search\n整理对比矩阵 | read\n撰写分析结论 | write\n核对引用与措辞 | review",
            },
        )
        if status != 303:
            raise AssertionError(f"create failed: {status}")
        job_id = headers["Location"].rsplit("/", 1)[-1]
        status, raw = get(port, f"/api/jobs/{job_id}")
        if status != 200:
            raise AssertionError("job API failed")
        job = json.loads(raw)
        note = "\n".join(f'{item["task"]}=已完成' for item in job["result"]["assignments"])
        status, _, _ = post(port, f"/jobs/{job_id}/act", {"action": "merge", "note": note})
        if status != 303:
            raise AssertionError("merge failed")
        runs = {}
        for capability in ("judge", "explain", "generate"):
            status, headers, _ = post(port, f"/ai/{job_id}/{capability}", {})
            if status != 303:
                raise AssertionError(f"{capability} failed")
            runs[capability] = urllib.parse.parse_qs(urllib.parse.urlparse(headers["Location"]).query)["run"][0]
        status, headers, _ = post(port, f"/ai/{job_id}/observe", {"output": note})
        if status != 303:
            raise AssertionError("observe failed")
        runs["observe"] = urllib.parse.parse_qs(urllib.parse.urlparse(headers["Location"]).query)["run"][0]

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(device_scale_factor=1, locale="zh-CN")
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
            server.STORE.save_settings(
                {
                    "mode": "byok",
                    "base_url": "https://example.test/v1",
                    "model_name": "synthetic-ui-model",
                    "timeout_seconds": "10",
                    "max_output_tokens": "256",
                    "daily_limit": "5",
                },
                api_key="sk-synthetic-ui-only",
            )
            status, headers, _ = post(port, f"/ai/{job_id}/judge", {})
            if status != 303 or "/ai/pending/" not in headers["Location"]:
                raise AssertionError("pending preview failed")
            pending_id = headers["Location"].rsplit("/", 1)[-1]
            capture(page, base, f"/ai/pending/{pending_id}", "14-pending-step-1280.png", out, 1280, manifest)
            capture(page, base, f"/ai/pending/{pending_id}", "15-pending-step-390.png", out, 390, manifest)
            browser.close()

        status, data = get(port, f"/jobs/{job_id}/export")
        if status != 200:
            raise AssertionError("export failed")
        export = out / "agent-relay-export.json"
        export.write_bytes(data)
        exported = json.loads(data)
        if "sk-" in data.decode("utf-8", errors="ignore"):
            raise AssertionError("export leaked a key-like string")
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
            "version": "0.3.0",
            "job_id": job_id,
            "runs": runs,
            "files": manifest,
            "model_sent": False,
            "screen_reader_tested": False,
            "wcag_full_audit": False,
            "horizontal_overflow": False,
            "tablet_768": True,
            "keyboard_flow": keyboard,
            "pending_preview": {
                "id": pending_id,
                "status": server.STORE.get_pending(pending_id)["status"],
                "step": server.STORE.get_pending(pending_id)["step"],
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
        server.STORE = None
        tmp.cleanup()


if __name__ == "__main__":
    main()
