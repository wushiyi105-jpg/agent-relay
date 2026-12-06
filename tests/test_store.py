import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import domain
from app.store import Store


def _pending(store, job_id="a" * 12, ttl=600):
    messages = [{"role": "user", "content": "hello"}]
    return store.create_pending(
        job_id=job_id,
        capability="judge",
        payload={},
        messages=messages,
        preview="preview",
        request={"model": "test-model"},
        job_digest=domain.digest({"job": 1}),
        config_digest=store.config_digest(),
        send_digest=domain.digest(messages),
        job_snapshot={"goal": "g"},
        config_snapshot=store.config_snapshot(),
        ttl_seconds=ttl,
    )


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app.db"
        self.store = Store(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_migration_is_versioned_and_adds_columns(self):
        with self.store._db() as conn:
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            record_columns = {row[1] for row in conn.execute("PRAGMA table_info(records)")}
            pending_columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_pending)")}
        self.assertEqual(version, 2)
        self.assertIn("updated_at", record_columns)
        self.assertTrue({"job_digest", "config_digest", "send_digest", "attempted_at"} <= pending_columns)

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
        self.assertEqual(version, 2)
        self.assertEqual(store.get("old")["id"], "old")

    def test_settings_encrypt_key_and_never_return_plaintext(self):
        saved = self.store.save_settings(
            {
                "mode": "byok",
                "base_url": "https://example.test/v1",
                "model_name": "demo-model",
                "timeout_seconds": "12",
                "max_output_tokens": "700",
                "daily_limit": "9",
            },
            api_key="sk-test-secret",
        )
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
        self.store.save_settings({"mode": "local", "model_name": "one"})
        second = self.store.config_digest()
        self.assertNotEqual(first, second)
        self.store.save_settings({"mode": "local", "model_name": "two"})
        self.assertNotEqual(second, self.store.config_digest())

    def test_pending_claim_consumes_budget_once(self):
        self.store.save_settings(
            {"mode": "byok", "base_url": "https://example.test/v1", "model_name": "m", "daily_limit": "1"},
            api_key="k",
        )
        p1 = _pending(self.store)
        p2 = _pending(self.store)
        messages = p1["messages"]
        claimed = self.store.claim_pending(
            p1["id"],
            p1["job_id"],
            1,
            job_digest=domain.digest({"job": 1}),
            config_digest=self.store.config_digest(),
            send_digest=domain.digest(messages),
        )
        self.assertEqual(claimed["status"], "running")
        self.assertEqual(self.store.remote_attempts_today(), 1)
        with self.assertRaises(ValueError):
            self.store.claim_pending(
                p2["id"],
                p2["job_id"],
                1,
                job_digest=domain.digest({"job": 1}),
                config_digest=self.store.config_digest(),
                send_digest=domain.digest(p2["messages"]),
            )
        self.assertEqual(self.store.get_pending(p2["id"])["status"], "pending")

    def test_stale_confirmation_marks_request_stale(self):
        pending = _pending(self.store)
        with self.assertRaises(ValueError):
            self.store.claim_pending(
                pending["id"],
                pending["job_id"],
                20,
                job_digest="different",
                config_digest=domain.digest({"config": 1}),
                send_digest=domain.digest(pending["messages"]),
            )
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_expired_confirmation_cannot_be_claimed(self):
        pending = _pending(self.store, ttl=-1)
        with self.assertRaises(ValueError):
            self.store.claim_pending(
                pending["id"],
                pending["job_id"],
                20,
                job_digest=domain.digest({"job": 1}),
                config_digest=self.store.config_digest(),
                send_digest=domain.digest(pending["messages"]),
            )
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "expired")

    def test_cancel_only_pending(self):
        pending = _pending(self.store)
        self.assertTrue(self.store.cancel_pending(pending["id"], pending["job_id"]))
        self.assertFalse(self.store.cancel_pending(pending["id"], pending["job_id"]))
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "cancelled")

    def test_run_and_job_persistence(self):
        job = self.store.save(
            domain.KIND,
            {"goal": "g", "roles": "r: search", "tasks": "a | search"},
            domain.create({"goal": "g", "roles": "r: search", "tasks": "a | search"}),
        )
        run = self.store.save_run(job["id"], "judge", {}, {"verdict": "review"}, provider="local")
        self.assertEqual(self.store.get_run(run["id"])["output"]["verdict"], "review")
        self.assertEqual(self.store.list_runs(job["id"])[0]["id"], run["id"])
        self.assertEqual(self.store.counts()["jobs"], 1)


if __name__ == "__main__":
    unittest.main()
