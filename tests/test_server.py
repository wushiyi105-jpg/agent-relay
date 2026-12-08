import http.client
import json
import re
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

from app import server
from app.store import Store


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        server.STORE = Store(Path(self.tmp.name) / "app.db")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_port

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STORE = None
        self.tmp.cleanup()

    def request(self, method, path, data=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {}
        body = None
        if data is not None:
            body = urlencode(data)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        result = (response.status, dict(response.getheaders()), raw)
        conn.close()
        return result

    def create_job(self):
        status, headers, _ = self.request(
            "POST",
            "/jobs/create",
            {
                "goal": "竞品分析",
                "roles": "researcher: search\nwriter: write",
                "tasks": "收集资料 | search\n写结论 | write",
            },
        )
        self.assertEqual(status, 303)
        match = re.search(r"/jobs/([a-f0-9]{12})", headers["Location"])
        self.assertIsNotNone(match)
        return match.group(1)

    def test_health_and_pages(self):
        status, _, raw = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["schema"], 4)
        status, _, raw = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("把一次多智能体协作说清楚", raw)
        status, _, raw = self.request("GET", "/jobs/new")
        self.assertEqual(status, 200)
        self.assertIn("新建接力任务", raw)
        status, _, raw = self.request("GET", "/ai/settings")
        self.assertEqual(status, 200)
        self.assertNotIn("sk-", raw)

    def test_create_merge_and_export(self):
        job_id = self.create_job()
        status, _, raw = self.request("GET", f"/jobs/{job_id}")
        self.assertEqual(status, 200)
        self.assertIn("角色泳道", raw)
        self.assertIn("researcher", raw)
        self.assertIn("本地规则草稿", raw)
        status, _, _ = self.request("POST", f"/jobs/{job_id}/act", {"action": "merge", "note": "收集资料=已收集"})
        self.assertEqual(status, 400)
        status, _, _ = self.request("POST", f"/jobs/{job_id}/manual")
        self.assertEqual(status, 303)
        status, _, _ = self.request(
            "POST",
            f"/jobs/{job_id}/act",
            {"action": "merge", "note": "收集资料=已收集\n写结论=已写"},
        )
        self.assertEqual(status, 303)
        status, _, raw = self.request("GET", f"/api/jobs/{job_id}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["result"]["coverage"], 1)
        status, _, raw = self.request("GET", f"/jobs/{job_id}/export")
        self.assertEqual(status, 200)
        exported = json.loads(raw)
        self.assertFalse(exported["model_sent"])
        self.assertEqual(exported["plan_source"], "manual")
        self.assertNotIn("api_key", raw)
        self.assertEqual(exported["job"]["result"]["status"], "merged")

    def test_local_ai_run_and_audit(self):
        server.STORE.save_settings(
            {"mode": "local", "base_url": "https://example.test/v1", "model_name": "demo"},
            api_key="",
        )
        job_id = self.create_job()
        status, headers, _ = self.request("POST", f"/ai/{job_id}/judge")
        self.assertEqual(status, 303)
        self.assertIn("/jobs/", headers["Location"])
        status, _, raw = self.request("GET", headers["Location"])
        self.assertEqual(status, 200)
        self.assertIn("判断", raw)
        status, _, raw = self.request("GET", "/audit")
        self.assertEqual(status, 200)
        self.assertIn("本地规则", raw)

    def test_byok_settings_never_render_plaintext(self):
        status, _, _ = self.request(
            "POST",
            "/ai/settings",
            {
                "mode": "byok",
                "base_url": "https://example.test/v1",
                "model_name": "demo",
                "timeout_seconds": "10",
                "max_output_tokens": "500",
                "daily_limit": "3",
                "api_key": "sk-hidden",
            },
        )
        self.assertEqual(status, 303)
        status, _, raw = self.request("GET", "/ai/settings")
        self.assertEqual(status, 200)
        self.assertNotIn("sk-hidden", raw)
        self.assertIn("已保存 Key", raw)

    def test_invalid_create_returns_400(self):
        status, _, raw = self.request(
            "POST",
            "/jobs/create",
            {"goal": "", "roles": "bad", "tasks": "bad"},
        )
        self.assertEqual(status, 400)
        self.assertIn("输入无效", raw)

    def test_missing_page_returns_404(self):
        status, _, raw = self.request("GET", "/jobs/aaaaaaaaaaaa")
        self.assertEqual(status, 404)
        self.assertIn("未找到", raw)


if __name__ == "__main__":
    unittest.main()
