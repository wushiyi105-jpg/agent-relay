import json
import sqlite3
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from unittest import mock

from app import ai, domain, model
from app import store as store_module
from app.store import Store


class SyntheticModel(BaseHTTPRequestHandler):
    calls = 0
    mode = "ok"
    plan_choice = "first"
    actions: ClassVar[list[str]] = []
    requests: ClassVar[list[dict]] = []
    paths: ClassVar[list[str]] = []

    def _json(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls += 1
        type(self).requests.append(body)
        type(self).paths.append(self.path)
        if type(self).mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/leak")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if type(self).mode == "bad":
            content = "not json"
            action = "bad"
        else:
            turn = json.loads(body["messages"][1]["content"])
            observations = turn["tool_observations"]
            task = turn["task"]
            if type(self).mode == "skip" and not observations:
                action = "finish"
                result = self.final_payload(task)
            elif type(self).mode == "shell" and observations:
                action = "shell"
                result = {}
            elif type(self).mode == "loop" or not observations:
                action = "read_job"
                result = {}
            elif task == "observe" and not any(item["tool"] == "read_observed_output" for item in observations):
                coverage = observations[0]["result"].get("coverage", 0)
                if coverage < 1:
                    action = "read_observed_output"
                    result = {}
                else:
                    action = "finish"
                    result = self.final_payload(task, observations)
            else:
                action = "finish"
                result = self.final_payload(task, observations)
            type(self).actions.append(action)
            content = json.dumps({"action": action, "arguments": {}, "result": result}, ensure_ascii=False)
        self._json(
            200,
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    @staticmethod
    def final_payload(task, observations=None):
        if task == "plan":
            if SyntheticModel.mode == "bad_plan":
                return {"assignments": [], "note": "非法空规划"}
            snapshot = next((item["result"] for item in (observations or []) if item["tool"] == "read_job"), {})
            roles = snapshot.get("roles", {})
            specs = snapshot.get("task_specs", [])
            assignments = []
            for spec in specs:
                candidates = [name for name, skills in roles.items() if spec["skill"] in skills]
                if not candidates:
                    continue
                owner = candidates[-1] if SyntheticModel.plan_choice == "second" else candidates[0]
                assignments.append(
                    {"task": spec["name"], "owner": owner, "reason": f"合成规划选择 {owner}"}
                )
            return {"assignments": assignments, "note": f"合成模型规划 {SyntheticModel.plan_choice}"}
        if task == "judge":
            return {"verdict": "review", "reason": "仍有未合并任务", "evidence": ["a"]}
        if task == "explain":
            return {"narrative": "链", "bottleneck": "r", "critical_path": ["a"], "findings": ["f"]}
        if task == "generate":
            return {
                "checklist": ["c1", "c2", "c3", "c4"],
                "handoffs": [{"from": "r", "to": "w", "task": "b", "message": "m", "acceptance": "a"}],
                "note": "draft",
            }
        return {"notes": ["模型候选解释"]}

    def log_message(self, *args):
        return


class AITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), SyntheticModel)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "app.db")
        self.store.save_settings(
            {
                "mode": "byok",
                "base_url": self.base,
                "model_name": "test-model",
                "timeout_seconds": "5",
                "max_output_tokens": "256",
                "daily_limit": "20",
            },
            api_key="sk-test",
        )
        self.payload = {
            "goal": "竞品分析",
            "roles": "r: search\nw: write",
            "tasks": "a | search\nb | write",
        }
        self.job = self.store.save(domain.KIND, self.payload, domain.create(self.payload))
        SyntheticModel.calls = 0
        SyntheticModel.mode = "ok"
        SyntheticModel.plan_choice = "first"
        SyntheticModel.actions = []
        SyntheticModel.requests = []
        SyntheticModel.paths = []

    def tearDown(self):
        self.tmp.cleanup()

    def drive(self, pending):
        outcome = {"kind": "pending", "pending": pending["pending"]}
        for _ in range(6):
            if outcome["kind"] == "run":
                return outcome["run"]
            outcome = ai.confirm(self.store, outcome["pending"])
        self.fail("模型步骤没有在 4 步内结束")

    def test_preview_never_sends_and_starts_with_empty_observations(self):
        pending = ai.preview(self.store, self.job, "judge")
        self.assertEqual(pending["kind"], "pending")
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertNotIn("sk-test", json.dumps(pending["pending"]["request_json"]))
        turn = json.loads(pending["pending"]["messages"][1]["content"])
        self.assertEqual(turn["step"], 0)
        self.assertEqual(turn["tool_observations"], [])
        self.assertEqual(pending["pending"]["trace"], [])

    def test_preview_uses_consistent_request_and_snapshot(self):
        pending = ai.preview(self.store, self.job, "judge")
        record = pending["pending"]
        request = record["request_json"]
        config = record["config_snapshot"]
        self.assertEqual(request["model"], config["model_name"])
        self.assertEqual(request["base_url"], config["base_url"])
        self.assertEqual(request["endpoint"], self.base + "/chat/completions")
        self.assertEqual(request["max_tokens"], config["max_output_tokens"])
        self.assertEqual(request["timeout"], config["timeout_seconds"])
        self.assertEqual(record["config_digest"], domain.digest(config))
        self.assertIn(request["endpoint"], record["preview"])
        self.assertIn(request["model"], record["preview"])

    def test_preview_transaction_holds_snapshot_during_config_aba(self):
        initial = self.store.config_snapshot()
        read_done = threading.Event()
        release = threading.Event()
        original = store_module._settings_from_raw
        result = {}

        def blocked(raw, key_path):
            settings = original(raw, key_path)
            if threading.current_thread().name == "preview-read":
                read_done.set()
                if not release.wait(5):
                    raise AssertionError("preview barrier timed out")
            return settings

        def build_preview():
            try:
                result["pending"] = ai.preview(self.store, self.job, "judge")
            except Exception as exc:  # noqa: BLE001 - capture worker failure for assertion
                result["error"] = exc

        with mock.patch.object(store_module, "_settings_from_raw", side_effect=blocked):
            thread = threading.Thread(target=build_preview, name="preview-read")
            thread.start()
            self.assertTrue(read_done.wait(5), "preview did not reach the barrier")
            self.store.save_settings(
                {
                    "mode": "byok",
                    "base_url": "https://b.example/v1",
                    "model_name": "model-b",
                    "timeout_seconds": "7",
                    "max_output_tokens": "128",
                    "daily_limit": "9",
                },
                api_key="sk-b",
            )
            self.store.save_settings(
                {
                    "mode": "byok",
                    "base_url": initial["base_url"],
                    "model_name": initial["model_name"],
                    "timeout_seconds": str(initial["timeout_seconds"]),
                    "max_output_tokens": str(initial["max_output_tokens"]),
                    "daily_limit": str(initial["daily_limit"]),
                },
                api_key="sk-test",
            )
            self.assertNotEqual(self.store.config_snapshot()["generation"], initial["generation"])
            self.assertEqual(self.store.config_snapshot()["key_fingerprint"], initial["key_fingerprint"])
            release.set()
            thread.join(5)
            self.assertFalse(thread.is_alive(), "preview thread did not finish")

        self.assertNotIn("error", result)
        pending = result["pending"]["pending"]
        request = pending["request_json"]
        config = pending["config_snapshot"]
        self.assertEqual(request["model"], initial["model_name"])
        self.assertEqual(request["base_url"], initial["base_url"])
        self.assertEqual(config["model_name"], initial["model_name"])
        self.assertEqual(config["generation"], initial["generation"])
        self.assertEqual(pending["config_digest"], domain.digest(config))
        self.assertIn(request["endpoint"], pending["preview"])
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending)
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_config_change_between_tool_steps_blocks_next_send(self):
        initial = self.store.config_snapshot()
        pending = ai.preview(self.store, self.job, "judge")
        first_request = pending["pending"]["request_json"]
        outcome = ai.confirm(self.store, pending["pending"])
        self.assertEqual(outcome["kind"], "pending")
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(SyntheticModel.paths[0], "/v1/chat/completions")
        sent = SyntheticModel.requests[0]
        self.assertEqual(sent["model"], first_request["model"])
        self.assertEqual(sent["messages"], first_request["messages"])
        self.assertEqual(sent["max_tokens"], first_request["max_tokens"])

        next_pending = outcome["pending"]
        self.assertEqual(next_pending["step"], 1)
        self.store.save_settings(
            {
                "mode": "byok",
                "base_url": "https://b.example/v1",
                "model_name": "model-b",
                "timeout_seconds": "7",
                "max_output_tokens": "128",
                "daily_limit": "9",
            },
            api_key="sk-b",
        )
        self.store.save_settings(
            {
                "mode": "byok",
                "base_url": initial["base_url"],
                "model_name": initial["model_name"],
                "timeout_seconds": str(initial["timeout_seconds"]),
                "max_output_tokens": str(initial["max_output_tokens"]),
                "daily_limit": str(initial["daily_limit"]),
            },
            api_key="sk-test",
        )
        with self.assertRaises(ValueError):
            ai.confirm(self.store, next_pending)
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(self.store.get_pending(next_pending["id"])["status"], "stale")

    def test_used_http_target_matches_confirmed_request(self):
        pending = ai.preview(self.store, self.job, "judge")
        request = pending["pending"]["request_json"]
        ai.confirm(self.store, pending["pending"])
        sent = SyntheticModel.requests[0]
        self.assertEqual(SyntheticModel.paths[0], "/v1/chat/completions")
        self.assertEqual(sent["model"], request["model"])
        self.assertEqual(sent["messages"], request["messages"])
        self.assertEqual(sent["max_tokens"], request["max_tokens"])

    def test_config_a_to_b_to_a_invalidates_without_sending(self):
        pending = ai.preview(self.store, self.job, "judge")
        original = pending["pending"]["config_snapshot"]
        self.store.save_settings({"mode": "byok", "model_name": "other"}, api_key="sk-test")
        self.store.save_settings(
            {
                "mode": "byok",
                "base_url": original["base_url"],
                "model_name": original["model_name"],
                "timeout_seconds": str(original["timeout_seconds"]),
                "max_output_tokens": str(original["max_output_tokens"]),
                "daily_limit": str(original["daily_limit"]),
            },
            api_key="sk-test",
        )
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_service_uses_injected_model_port(self):
        class FakePort:
            calls = 0

            def complete(self, **kwargs):
                FakePort.calls += 1
                if FakePort.calls == 1:
                    content = json.dumps({"action": "read_job", "arguments": {}, "result": {}})
                else:
                    content = json.dumps(
                        {
                            "action": "finish",
                            "arguments": {},
                            "result": {"verdict": "review", "reason": "ok", "evidence": []},
                        }
                    )
                return model.ModelResult(content=content, input_tokens=1, output_tokens=1, latency_ms=1)

            def probe(self, base_url, api_key, timeout):
                return None

        service = ai.AIService(self.store, FakePort())
        pending = service.preview(self.job, "judge")
        first = service.confirm(pending["pending"])
        self.assertEqual(first["kind"], "pending")
        run = service.confirm(first["pending"])
        self.assertEqual(run["kind"], "run")
        self.assertEqual(run["run"]["provider"], "byok")
        self.assertEqual(FakePort.calls, 2)

    def test_stepwise_observe_trace_and_tool_choice(self):
        run = self.drive(ai.preview(self.store, self.job, "observe", {"output": "a=done"}))
        self.assertEqual(SyntheticModel.actions, ["read_job", "read_observed_output", "finish"])
        self.assertEqual(SyntheticModel.calls, 3)
        self.assertTrue(run["output"]["authoritative"])
        self.assertEqual(run["output"]["coverage"], 0.5)
        self.assertEqual(run["output"]["model_notes"], ["模型候选解释"])
        self.assertEqual(run["output"]["_meta"]["tools"], ["read_job", "read_observed_output", "finish"])
        self.assertEqual(len(run["output"]["_meta"]["tool_trace"]), 2)
        first = json.loads(SyntheticModel.requests[0]["messages"][1]["content"])
        second = json.loads(SyntheticModel.requests[1]["messages"][1]["content"])
        third = json.loads(SyntheticModel.requests[2]["messages"][1]["content"])
        self.assertEqual(first["tool_observations"], [])
        self.assertEqual([item["tool"] for item in second["tool_observations"]], ["read_job"])
        self.assertEqual(
            [item["tool"] for item in third["tool_observations"]],
            ["read_job", "read_observed_output"],
        )

    def test_two_observations_choose_different_next_action(self):
        confirmed = domain.manual_route(self.job["result"])
        self.job = self.store.update_result(self.job["id"], confirmed)
        merged = domain.act(
            self.job,
            "merge",
            {"note": "a=done\nb=done"},
        )
        self.job = self.store.update_result(self.job["id"], merged)
        run = self.drive(ai.preview(self.store, self.job, "observe", {"output": "a=done\nb=done"}))
        self.assertEqual(SyntheticModel.actions, ["read_job", "finish"])
        self.assertEqual(run["output"]["coverage"], 1.0)
        self.assertNotIn("read_observed_output", run["output"]["_meta"]["tools"])

    def test_four_capabilities_finish_without_sending_more_than_confirmed(self):
        cases = {
            "judge": {},
            "explain": {},
            "generate": {},
            "observe": {"output": "a=done"},
        }
        for capability, payload in cases.items():
            with self.subTest(capability=capability):
                before = SyntheticModel.calls
                pending = ai.preview(self.store, self.job, capability, payload)
                self.assertEqual(SyntheticModel.calls, before)
                run = self.drive(pending)
                self.assertEqual(run["provider"], "byok")
                self.assertEqual(run["capability"], capability)
                self.assertGreater(SyntheticModel.calls, before)
                self.assertEqual(run["output"]["_meta"]["tools"][0], "read_job")

    def test_config_change_invalidates_confirmation_without_sending(self):
        pending = ai.preview(self.store, self.job, "judge")
        self.store.save_settings({"mode": "byok", "model_name": "other-model"})
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_key_change_invalidates_confirmation_without_sending(self):
        pending = ai.preview(self.store, self.job, "judge")
        self.store.save_settings({"mode": "byok", "model_name": "test-model"}, api_key="sk-new")
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_key_deletion_and_endpoint_change_invalidate_confirmation(self):
        pending = ai.preview(self.store, self.job, "judge")
        self.store.save_settings(
            {"mode": "byok", "base_url": "https://other.example/v1", "model_name": "test-model"}
        )
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")
        other = ai.preview(self.store, self.job, "judge")
        self.store.save_settings({"mode": "local"}, clear_key=True)
        with self.assertRaises(ValueError):
            ai.confirm(self.store, other["pending"])
        self.assertEqual(SyntheticModel.calls, 0)

    def test_cancelled_confirmation_never_sends(self):
        pending = ai.preview(self.store, self.job, "judge")
        self.assertTrue(self.store.cancel_pending(pending["pending"]["id"], pending["pending"]["job_id"]))
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "cancelled")

    def test_failed_step_cannot_be_reclaimed_and_new_preview_still_works(self):
        pending = ai.preview(self.store, self.job, "judge")
        claimed = self.store.claim_authorized(pending["pending"]["id"], pending["pending"]["job_id"])
        self.assertTrue(self.store.fail_pending(pending["pending"]["id"], claimed["claim_token"], "boom"))
        with self.assertRaises(ValueError):
            self.store.claim_authorized(pending["pending"]["id"], pending["pending"]["job_id"])
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "failed")
        run = self.drive(ai.preview(self.store, self.job, "judge"))
        self.assertEqual(run["capability"], "judge")

    def test_task_change_invalidates_confirmation_without_sending(self):
        pending = ai.preview(self.store, self.job, "judge")
        confirmed = domain.manual_route(self.job["result"])
        self.job = self.store.update_result(self.job["id"], confirmed)
        changed = domain.act(self.job, "merge", {"note": "a=done"})
        self.store.update_result(self.job["id"], changed)
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_bad_model_json_marks_pending_failed(self):
        SyntheticModel.mode = "bad"
        pending = ai.preview(self.store, self.job, "judge")
        with self.assertRaises(ai.AIError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "failed")
        self.assertEqual(self.store.list_runs(self.job["id"]), [])

    def test_finish_without_read_job_is_rejected(self):
        SyntheticModel.mode = "skip"
        pending = ai.preview(self.store, self.job, "judge")
        with self.assertRaises(ai.AIError):
            ai.confirm(self.store, pending["pending"])
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "failed")
        self.assertEqual(self.store.list_runs(self.job["id"]), [])

    def test_unknown_tool_is_rejected(self):
        SyntheticModel.mode = "shell"
        pending = ai.preview(self.store, self.job, "judge")
        first = ai.confirm(self.store, pending["pending"])
        self.assertEqual(first["kind"], "pending")
        with self.assertRaises(ai.AIError):
            ai.confirm(self.store, first["pending"])
        self.assertEqual(self.store.get_pending(first["pending"]["id"])["status"], "failed")

    def test_loop_is_terminated_at_four_steps(self):
        SyntheticModel.mode = "loop"
        outcome = {"kind": "pending", "pending": ai.preview(self.store, self.job, "judge")["pending"]}
        for _ in range(3):
            outcome = ai.confirm(self.store, outcome["pending"])
            self.assertEqual(outcome["kind"], "pending")
        with self.assertRaises(ai.AIError):
            ai.confirm(self.store, outcome["pending"])
        self.assertEqual(self.store.get_pending(outcome["pending"]["id"])["status"], "failed")
        self.assertEqual(SyntheticModel.calls, 4)

    def test_plan_is_model_core_path_and_updates_job_atomically(self):
        pending = ai.preview(self.store, self.job, "plan")
        run = self.drive(pending)
        self.assertEqual(run["capability"], "plan")
        self.assertEqual(run["provider"], "byok")
        job = self.store.get(self.job["id"])
        self.assertEqual(job["result"]["plan_source"], "model")
        self.assertTrue(job["result"]["authoritative"])
        self.assertEqual(job["result"]["status"], "routed")
        self.assertEqual([item["owner"] for item in job["result"]["assignments"]], ["r", "w"])
        self.assertEqual(SyntheticModel.calls, 2)
        self.assertEqual([item["tool"] for item in run["output"]["_meta"]["tool_trace"]], ["read_job"])

    def test_two_model_plans_produce_different_owners(self):
        payload = {"goal": "冲突裁决", "roles": "r: search\nw: search", "tasks": "a | search\nb | search"}
        first_job = self.store.save(domain.KIND, payload, domain.create(payload))
        SyntheticModel.plan_choice = "first"
        first = self.drive(ai.preview(self.store, first_job, "plan"))
        second_job = self.store.save(domain.KIND, payload, domain.create(payload))
        SyntheticModel.plan_choice = "second"
        second = self.drive(ai.preview(self.store, second_job, "plan"))
        first_result = self.store.get(first_job["id"])["result"]
        second_result = self.store.get(second_job["id"])["result"]
        self.assertEqual([item["owner"] for item in first_result["assignments"]], ["r", "r"])
        self.assertEqual([item["owner"] for item in second_result["assignments"]], ["w", "w"])
        self.assertNotEqual(first["output"]["assignments"], second["output"]["assignments"])
        self.assertEqual(first_result["plan_source"], "model")
        self.assertEqual(second_result["plan_source"], "model")

    def test_invalid_plan_keeps_draft_and_saves_no_run(self):
        SyntheticModel.mode = "bad_plan"
        pending = ai.preview(self.store, self.job, "plan")
        first = ai.confirm(self.store, pending["pending"])
        with self.assertRaises(ai.AIError):
            ai.confirm(self.store, first["pending"])
        self.assertEqual(self.store.get_pending(first["pending"]["id"])["status"], "failed")
        job = self.store.get(self.job["id"])
        self.assertEqual(job["result"]["status"], "draft")
        self.assertEqual(job["result"]["plan_source"], "local-draft")
        self.assertEqual(self.store.list_runs(self.job["id"]), [])

    def test_plan_unavailable_without_model(self):
        self.store.save_settings(
            {"mode": "local", "base_url": self.base, "model_name": "no-model"},
            api_key="",
        )
        with self.assertRaises(ai.AIError):
            ai.preview(self.store, self.job, "plan")
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get(self.job["id"])["result"]["status"], "draft")

    def test_plan_write_interruption_rolls_back_record_and_run(self):
        pending = ai.preview(self.store, self.job, "plan")
        first = ai.confirm(self.store, pending["pending"])
        with self.store._db() as conn:
            conn.execute(
                "CREATE TRIGGER fail_plan_record BEFORE UPDATE ON records "
                "BEGIN SELECT RAISE(ABORT, 'plan write interrupted'); END"
            )
            conn.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            ai.confirm(self.store, first["pending"])
        job = self.store.get(self.job["id"])
        self.assertEqual(job["result"]["status"], "draft")
        self.assertEqual(job["result"]["plan_source"], "local-draft")
        self.assertEqual(self.store.list_runs(self.job["id"]), [])
        with self.store._db() as conn:
            conn.execute("DROP TRIGGER fail_plan_record")
            conn.commit()
        retry = self.drive(ai.preview(self.store, job, "plan"))
        self.assertEqual(retry["capability"], "plan")
        self.assertEqual(self.store.get(self.job["id"])["result"]["plan_source"], "model")

    def test_redirect_is_refused(self):
        SyntheticModel.mode = "redirect"
        with self.assertRaises(model.ModelError):
            model.complete(
                base_url=self.base + "/redirect",
                api_key="sk-test",
                model="test-model",
                messages=[{"role": "user", "content": "hello"}],
                max_tokens=64,
                timeout=5,
            )


if __name__ == "__main__":
    unittest.main()
