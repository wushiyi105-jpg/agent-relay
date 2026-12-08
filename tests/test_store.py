import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from app import domain
from app.store import Store


def _job(store, goal="竞品分析"):
    payload = {"goal": goal, "roles": "r: search\nw: write", "tasks": "a | search\nb | write"}
    return store.save(domain.KIND, payload, domain.manual_route(domain.create(payload)))


def _pending(store, job_id, ttl=600):
    messages = [{"role": "user", "content": "hello"}]
    config = store.config_snapshot()
    request = {
        "base_url": config["base_url"],
        "endpoint": config["base_url"].rstrip("/") + "/chat/completions",
        "model": config["model_name"],
        "messages": messages,
        "max_tokens": int(config["max_output_tokens"]),
        "timeout": int(config["timeout_seconds"]),
    }
    return store.create_pending(
        job_id=job_id,
        capability="judge",
        payload={},
        messages=messages,
        preview="preview",
        request=request,
        job_digest=domain.digest(store.get(job_id)["result"]),
        config_digest=store.config_digest(),
        send_digest=domain.digest(messages),
        job_snapshot={"goal": "g"},
        config_snapshot=config,
        ttl_seconds=ttl,
    )


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app.db"
        self.store = Store(self.path)
        self.store.save_settings(
            {"mode": "byok", "base_url": "https://example.test/v1", "model_name": "m", "daily_limit": "5"},
            api_key="sk-test-secret",
        )
        self.job = _job(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_migration_is_versioned_and_adds_columns(self):
        with self.store._db() as conn:
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            record_columns = {row[1] for row in conn.execute("PRAGMA table_info(records)")}
            pending_columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_pending)")}
        self.assertEqual(version, 4)
        self.assertIn("updated_at", record_columns)
        self.assertTrue(
            {
                "job_digest",
                "config_digest",
                "send_digest",
                "attempted_at",
                "session_id",
                "step",
                "trace",
                "claim_token",
                "parent_id",
            }
            <= pending_columns
        )

    def test_upgrades_legacy_records_table(self):
        legacy = Path(self.tmp.name) / "legacy.db"
        conn = sqlite3.connect(legacy)
        try:
            with conn:
                conn.execute(
                    "CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT NOT NULL, "
                    "payload TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL)"
                )
                conn.execute(
                    "INSERT INTO records VALUES ('old', 'relay_job', '{}', '{}', '2026-01-01T00:00:00+00:00')"
                )
        finally:
            conn.close()
        store = Store(legacy)
        with store._db() as conn:
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        self.assertEqual(version, 4)
        self.assertEqual(store.get("old")["id"], "old")

    def test_settings_encrypt_key_and_never_return_plaintext(self):
        saved = self.store.get_settings()
        self.assertTrue(saved["api_key_saved"])
        self.assertNotIn("sk-test-secret", json.dumps(saved))
        self.assertEqual(self.store.get_api_key(), "sk-test-secret")
        with self.store._db() as conn:
            raw = conn.execute("SELECT value FROM settings WHERE key='api_key_ciphertext'").fetchone()[0]
        self.assertNotIn("sk-test-secret", raw)
        snapshot = self.store.config_snapshot()
        self.assertNotIn("sk-test-secret", json.dumps(snapshot))
        self.assertEqual(len(snapshot["key_fingerprint"]), 12)

    def test_config_digest_changes_with_model_or_key(self):
        first = self.store.config_digest()
        self.store.save_settings({"mode": "byok", "model_name": "one"})
        second = self.store.config_digest()
        self.assertNotEqual(first, second)
        self.store.save_settings({"mode": "byok", "model_name": "one"}, api_key="new-key")
        self.assertNotEqual(second, self.store.config_digest())

    def test_preview_context_returns_one_generation(self):
        context = self.store.preview_context(self.job["id"])
        self.assertEqual(context["job"]["id"], self.job["id"])
        self.assertEqual(context["config_snapshot"]["model_name"], "m")
        self.assertEqual(
            context["config_digest"],
            domain.digest(context["config_snapshot"]),
        )
        self.assertGreaterEqual(context["config_snapshot"]["generation"], 1)

    def test_config_aba_is_detected_by_generation(self):
        pending = _pending(self.store, self.job["id"])
        original = self.store.config_snapshot()
        self.store.save_settings({"mode": "byok", "model_name": "other"}, api_key="sk-test-secret")
        self.store.save_settings(
            {
                "mode": "byok",
                "base_url": original["base_url"],
                "model_name": original["model_name"],
                "timeout_seconds": str(original["timeout_seconds"]),
                "max_output_tokens": str(original["max_output_tokens"]),
                "daily_limit": str(original["daily_limit"]),
            },
            api_key="sk-test-secret",
        )
        self.assertNotEqual(self.store.config_snapshot()["generation"], original["generation"])
        with self.assertRaises(ValueError):
            self.store.claim_authorized(pending["id"], pending["job_id"])
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_claim_authorized_binds_current_job_config_and_budget_once(self):
        self.store.save_settings(
            {"mode": "byok", "model_name": "m", "daily_limit": "1"}, api_key="k"
        )
        p1 = _pending(self.store, self.job["id"])
        p2 = _pending(self.store, self.job["id"])
        claimed = self.store.claim_authorized(p1["id"], p1["job_id"])
        self.assertEqual(claimed["pending"]["status"], "running")
        self.assertTrue(claimed["claim_token"])
        self.assertEqual(claimed["job"]["id"], self.job["id"])
        self.assertEqual(claimed["settings"]["_api_key"], "k")
        self.assertEqual(self.store.remote_attempts_today(), 1)
        with self.assertRaises(ValueError):
            self.store.claim_authorized(p2["id"], p2["job_id"])
        self.assertEqual(self.store.get_pending(p2["id"])["status"], "pending")

    def test_task_change_marks_confirmation_stale(self):
        pending = _pending(self.store, self.job["id"])
        changed = domain.act(self.job, "merge", {"note": "a=done"})
        self.store.update_result(self.job["id"], changed)
        with self.assertRaises(ValueError):
            self.store.claim_authorized(pending["id"], pending["job_id"])
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_config_and_key_change_marks_confirmation_stale(self):
        pending = _pending(self.store, self.job["id"])
        self.store.save_settings({"mode": "byok", "model_name": "other"}, api_key="new-key")
        with self.assertRaises(ValueError):
            self.store.claim_authorized(pending["id"], pending["job_id"])
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_tampered_send_digest_is_rejected(self):
        pending = _pending(self.store, self.job["id"])
        with self.store._db() as conn:
            conn.execute("UPDATE ai_pending SET send_digest='tampered' WHERE id=?", (pending["id"],))
        with self.assertRaises(ValueError):
            self.store.claim_authorized(pending["id"], pending["job_id"])
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_tampered_request_target_is_rejected(self):
        pending = _pending(self.store, self.job["id"])
        with self.store._db() as conn:
            request = json.loads(conn.execute("SELECT request_json FROM ai_pending WHERE id=?", (pending["id"],)).fetchone()[0])
            request["endpoint"] = "https://evil.example/v1/chat/completions"
            conn.execute("UPDATE ai_pending SET request_json=? WHERE id=?", (json.dumps(request), pending["id"]))
        with self.assertRaises(ValueError):
            self.store.claim_authorized(pending["id"], pending["job_id"])
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_expired_confirmation_cannot_be_claimed(self):
        pending = _pending(self.store, self.job["id"], ttl=-1)
        with self.assertRaises(ValueError):
            self.store.claim_authorized(pending["id"], pending["job_id"])
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "expired")

    def test_stale_running_lease_is_released(self):
        pending = _pending(self.store, self.job["id"])
        self.store.claim_authorized(pending["id"], pending["job_id"])
        with self.store._db() as conn:
            conn.execute(
                "UPDATE ai_pending SET started_at='2020-01-01T00:00:00+00:00' WHERE id=?",
                (pending["id"],),
            )
        self.assertEqual(self.store.recover_running(120), 1)
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "failed")

    def test_cancel_only_pending(self):
        pending = _pending(self.store, self.job["id"])
        self.assertTrue(self.store.cancel_pending(pending["id"], pending["job_id"]))
        self.assertFalse(self.store.cancel_pending(pending["id"], pending["job_id"]))
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "cancelled")

    def test_concurrent_claim_has_one_winner(self):
        pending = _pending(self.store, self.job["id"])
        results = []

        def claim():
            try:
                results.append(self.store.claim_authorized(pending["id"], pending["job_id"]))
            except ValueError as exc:
                results.append(str(exc))

        threads = [threading.Thread(target=claim) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        winners = [item for item in results if isinstance(item, dict)]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "running")

    def test_late_result_is_rejected_and_token_failure_is_conditioned(self):
        pending = _pending(self.store, self.job["id"])
        claimed = self.store.claim_authorized(pending["id"], pending["job_id"])
        changed = domain.act(self.job, "merge", {"note": "a=done"})
        self.store.update_result(self.job["id"], changed)
        with self.assertRaises(ValueError):
            self.store.complete_pending_with_run(
                pending["id"],
                claimed["claim_token"],
                claimed["job_digest"],
                capability="judge",
                payload={},
                output={"verdict": "review"},
                model_name="m",
                latency_ms=1,
                input_tokens=1,
                output_tokens=1,
            )
        self.assertTrue(self.store.fail_pending(pending["id"], claimed["claim_token"], "late"))
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "failed")
        self.assertEqual(self.store.list_runs(self.job["id"]), [])

    def test_duplicate_completion_is_rejected(self):
        pending = _pending(self.store, self.job["id"])
        claimed = self.store.claim_authorized(pending["id"], pending["job_id"])
        run = self.store.complete_pending_with_run(
            pending["id"],
            claimed["claim_token"],
            claimed["job_digest"],
            capability="judge",
            payload={},
            output={"verdict": "review"},
            model_name="m",
            latency_ms=1,
            input_tokens=1,
            output_tokens=1,
        )
        self.assertEqual(run["output"]["verdict"], "review")
        with self.assertRaises(ValueError):
            self.store.complete_pending_with_run(
                pending["id"],
                claimed["claim_token"],
                claimed["job_digest"],
                capability="judge",
                payload={},
                output={"verdict": "review"},
                model_name="m",
                latency_ms=1,
                input_tokens=1,
                output_tokens=1,
            )
        self.assertEqual(len(self.store.list_runs(self.job["id"])), 1)

    def test_run_and_job_persistence(self):
        run = self.store.save_run(self.job["id"], "judge", {}, {"verdict": "review"}, provider="local")
        self.assertEqual(self.store.get_run(run["id"])["output"]["verdict"], "review")
        self.assertEqual(self.store.list_runs(self.job["id"])[0]["id"], run["id"])
        self.assertEqual(self.store.counts()["jobs"], 1)


if __name__ == "__main__":
    unittest.main()
