from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import migrations, security

DEFAULT_SETTINGS = {
    "mode": "local",
    "base_url": "https://api.openai.com/v1",
    "model_name": "gpt-4o-mini",
    "timeout_seconds": 20,
    "max_output_tokens": 900,
    "daily_limit": 20,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _digest(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _as_int(value: Any, label: str, low: int, high: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是整数") from exc
    if not low <= parsed <= high:
        raise ValueError(f"{label}必须在 {low} 到 {high} 之间")
    return parsed


def _public(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["payload"] = json.loads(data["payload"])
    data["result"] = json.loads(data["result"])
    return data


class Store:
    def __init__(self, path: str | Path | None = None):
        configured = path or os.environ.get("APP_DB", "data/app.db")
        self.path = Path(configured)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.key_path = self.path.parent / ".agent-relay.key"
        self._init()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = self._conn()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init(self) -> None:
        with self._db() as conn:
            migrations.migrate(conn)
            conn.commit()

    # ---- jobs -------------------------------------------------------------
    def save(self, kind: str, payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        now = _now()
        with self._db() as conn:
            conn.execute(
                "INSERT INTO records (id, kind, payload, result, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (rid, kind, json.dumps(payload, ensure_ascii=False), json.dumps(result, ensure_ascii=False), now, now),
            )
            conn.commit()
        return self.get(rid)

    def update_result(self, rid: str, result: dict[str, Any]) -> dict[str, Any] | None:
        with self._db() as conn:
            conn.execute(
                "UPDATE records SET result = ?, updated_at = ? WHERE id = ?",
                (json.dumps(result, ensure_ascii=False), _now(), rid),
            )
            conn.commit()
        return self.get(rid)

    def get(self, rid: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM records WHERE id = ?", (rid,)).fetchone()
        return _public(row) if row else None

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._db() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM records WHERE kind = ? ORDER BY COALESCE(updated_at, created_at) DESC LIMIT ?",
                    (kind, max(1, min(limit, 500))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM records ORDER BY COALESCE(updated_at, created_at) DESC LIMIT ?",
                    (max(1, min(limit, 500)),),
                ).fetchall()
        return [_public(row) for row in rows]

    def counts(self) -> dict[str, int]:
        jobs = self.list(limit=500)
        merged = sum(1 for job in jobs if job["result"].get("status") == "merged")
        partial = sum(1 for job in jobs if job["result"].get("status") == "partial")
        return {"jobs": len(jobs), "merged": merged, "partial": partial}

    # ---- settings ---------------------------------------------------------
    def _settings_raw(self) -> dict[str, str]:
        with self._db() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def get_settings(self) -> dict[str, Any]:
        raw = self._settings_raw()
        values: dict[str, Any] = dict(DEFAULT_SETTINGS)
        for key in DEFAULT_SETTINGS:
            if key in raw:
                values[key] = raw[key]
        for key in ("timeout_seconds", "max_output_tokens", "daily_limit"):
            values[key] = int(values[key])
        ciphertext = raw.get("api_key_ciphertext", "")
        values["api_key_saved"] = bool(ciphertext)
        values["api_key_fingerprint"] = (
            hashlib.sha256(self.get_api_key().encode("utf-8")).hexdigest()[:12] if ciphertext else ""
        )
        return values

    def save_settings(
        self,
        values: dict[str, Any],
        *,
        api_key: str = "",
        clear_key: bool = False,
    ) -> dict[str, Any]:
        mode = str(values.get("mode", "local")).strip()
        if mode not in {"local", "byok"}:
            raise ValueError("模式只能是 local 或 byok")
        base_url = str(values.get("base_url", DEFAULT_SETTINGS["base_url"])).strip()
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("模型端点必须以 http:// 或 https:// 开头")
        model_name = str(values.get("model_name", DEFAULT_SETTINGS["model_name"])).strip()
        if len(model_name) > 120:
            raise ValueError("模型名不能超过 120 个字符")
        timeout_seconds = _as_int(values.get("timeout_seconds", 20), "超时", 1, 60)
        max_output_tokens = _as_int(values.get("max_output_tokens", 900), "输出 tokens", 64, 4000)
        daily_limit = _as_int(values.get("daily_limit", 20), "每日请求上限", 1, 200)
        if mode == "byok" and not model_name:
            raise ValueError("BYOK 模式必须填写模型名")
        existing_key = bool(self._settings_raw().get("api_key_ciphertext", ""))
        if mode == "byok" and (clear_key or not (existing_key or api_key.strip())):
            raise ValueError("BYOK 模式需要保存 API Key")

        updates: dict[str, str] = {
            "mode": mode,
            "base_url": base_url.rstrip("/"),
            "model_name": model_name,
            "timeout_seconds": str(timeout_seconds),
            "max_output_tokens": str(max_output_tokens),
            "daily_limit": str(daily_limit),
        }
        if clear_key:
            updates["api_key_ciphertext"] = ""
        elif api_key.strip():
            updates["api_key_ciphertext"] = security.encrypt_secret(api_key.strip(), self.key_path)
        with self._db() as conn:
            for key, value in updates.items():
                conn.execute(
                    "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    (key, value, _now()),
                )
            conn.commit()
        return self.get_settings()

    def get_api_key(self) -> str:
        raw = self._settings_raw()
        ciphertext = raw.get("api_key_ciphertext", "")
        return security.decrypt_secret(ciphertext, self.key_path) if ciphertext else ""

    def config_snapshot(self) -> dict[str, Any]:
        settings = self.get_settings()
        return {
            "mode": settings["mode"],
            "base_url": settings["base_url"],
            "model_name": settings["model_name"],
            "timeout_seconds": settings["timeout_seconds"],
            "max_output_tokens": settings["max_output_tokens"],
            "daily_limit": settings["daily_limit"],
            "key_fingerprint": settings["api_key_fingerprint"],
        }

    def config_digest(self) -> str:
        return _digest(self.config_snapshot())

    def key_fingerprint(self) -> str:
        return self.get_settings()["api_key_fingerprint"]

    def remote_attempts_today(self) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        with self._db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM ai_pending "
                "WHERE provider = 'byok' AND attempted_at IS NOT NULL AND substr(attempted_at, 1, 10) = ?",
                (today,),
            ).fetchone()
        return int(row["count"] if row else 0)

    # ---- pending confirmations -------------------------------------------
    def create_pending(
        self,
        *,
        job_id: str,
        capability: str,
        payload: dict[str, Any],
        messages: list[dict[str, str]],
        preview: str,
        request: dict[str, Any],
        job_digest: str,
        config_digest: str,
        send_digest: str,
        job_snapshot: dict[str, Any],
        config_snapshot: dict[str, Any],
        ttl_seconds: int = 600,
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=ttl_seconds)
        with self._db() as conn:
            conn.execute(
                "INSERT INTO ai_pending ("
                "id, job_id, capability, payload, messages, preview, request_json, provider, model, "
                "status, error, created_at, expires_at, job_digest, config_digest, send_digest, "
                "job_snapshot, config_snapshot, attempted_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    rid,
                    job_id,
                    capability,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(messages, ensure_ascii=False),
                    preview,
                    json.dumps(request, ensure_ascii=False),
                    "byok",
                    request["model"],
                    now.isoformat(timespec="seconds"),
                    expires.isoformat(timespec="seconds"),
                    job_digest,
                    config_digest,
                    send_digest,
                    json.dumps(job_snapshot, ensure_ascii=False),
                    json.dumps(config_snapshot, ensure_ascii=False),
                ),
            )
            conn.commit()
        return self.get_pending(rid, job_id)

    def get_pending(self, rid: str, job_id: str | None = None) -> dict[str, Any] | None:
        with self._db() as conn:
            if job_id:
                row = conn.execute(
                    "SELECT * FROM ai_pending WHERE id = ? AND job_id = ?", (rid, job_id)
                ).fetchone()
            else:
                row = conn.execute("SELECT * FROM ai_pending WHERE id = ?", (rid,)).fetchone()
        if not row:
            return None
        data = dict(row)
        for field in ("payload", "messages", "request_json", "job_snapshot", "config_snapshot"):
            data[field] = json.loads(data[field])
        return data

    def claim_pending(
        self,
        rid: str,
        job_id: str,
        daily_limit: int,
        *,
        job_digest: str,
        config_digest: str,
        send_digest: str,
    ) -> dict[str, Any]:
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM ai_pending WHERE id = ? AND job_id = ?", (rid, job_id)
            ).fetchone()
            if not row:
                raise ValueError("待确认请求不存在")
            if row["status"] != "pending":
                raise ValueError(f"待确认请求状态为 {row['status']}，不能重复确认")
            if row["expires_at"] < _now():
                conn.execute(
                    "UPDATE ai_pending SET status='expired', finished_at=? WHERE id=?",
                    (_now(), rid),
                )
                conn.commit()
                raise ValueError("待确认请求已过期，请重新生成")
            if (
                row["job_digest"] != job_digest
                or row["config_digest"] != config_digest
                or row["send_digest"] != send_digest
            ):
                conn.execute(
                    "UPDATE ai_pending SET status='stale', error=?, finished_at=? WHERE id=?",
                    ("任务、配置或发送内容在确认前发生变化", _now(), rid),
                )
                conn.commit()
                raise ValueError("任务、配置或发送内容已变化，原确认作废")
            today = datetime.now(timezone.utc).date().isoformat()
            count = conn.execute(
                "SELECT COUNT(*) AS count FROM ai_pending "
                "WHERE provider='byok' AND attempted_at IS NOT NULL AND substr(attempted_at,1,10)=?",
                (today,),
            ).fetchone()["count"]
            if int(count) >= daily_limit:
                raise ValueError("今日 BYOK 请求次数已达上限")
            now = _now()
            conn.execute(
                "UPDATE ai_pending SET status='running', started_at=?, attempted_at=? WHERE id=?",
                (now, now, rid),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        pending = self.get_pending(rid, job_id)
        if not pending:
            raise ValueError("待确认请求不存在")
        return pending

    def complete_pending(self, rid: str) -> None:
        with self._db() as conn:
            conn.execute(
                "UPDATE ai_pending SET status='completed', finished_at=? WHERE id=?",
                (_now(), rid),
            )
            conn.commit()

    def fail_pending(self, rid: str, error: str) -> None:
        with self._db() as conn:
            conn.execute(
                "UPDATE ai_pending SET status='failed', error=?, finished_at=? WHERE id=?",
                (error[:1000], _now(), rid),
            )
            conn.commit()

    def cancel_pending(self, rid: str, job_id: str) -> bool:
        with self._db() as conn:
            cursor = conn.execute(
                "UPDATE ai_pending SET status='cancelled', finished_at=? "
                "WHERE id=? AND job_id=? AND status='pending'",
                (_now(), rid, job_id),
            )
            conn.commit()
            return cursor.rowcount == 1

    def list_pending(self, job_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT id FROM ai_pending WHERE job_id = ? AND status='pending' "
                "ORDER BY created_at DESC LIMIT ?",
                (job_id, max(1, min(limit, 50))),
            ).fetchall()
        return [item for row in rows if (item := self.get_pending(row["id"], job_id))]

    # ---- AI runs ----------------------------------------------------------
    def save_run(
        self,
        job_id: str,
        capability: str,
        payload: dict[str, Any],
        output: dict[str, Any],
        *,
        provider: str = "local",
        model: str = "",
        latency_ms: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        with self._db() as conn:
            conn.execute(
                "INSERT INTO ai_runs (id, job_id, capability, input, output, provider, model, "
                "latency_ms, input_tokens, output_tokens, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rid,
                    job_id,
                    capability,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    provider,
                    model,
                    max(0, latency_ms),
                    max(0, input_tokens),
                    max(0, output_tokens),
                    _now(),
                ),
            )
            conn.commit()
        return self.get_run(rid)

    def get_run(self, rid: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM ai_runs WHERE id = ?", (rid,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["input"] = json.loads(data["input"])
        data["output"] = json.loads(data["output"])
        return data

    def list_runs(self, job_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._db() as conn:
            if job_id:
                rows = conn.execute(
                    "SELECT * FROM ai_runs WHERE job_id = ? ORDER BY created_at DESC LIMIT ?",
                    (job_id, max(1, min(limit, 200))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ai_runs ORDER BY created_at DESC LIMIT ?",
                    (max(1, min(limit, 200)),),
                ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            data["input"] = json.loads(data["input"])
            data["output"] = json.loads(data["output"])
            result.append(data)
        return result

    def run_counts(self) -> dict[str, int]:
        with self._db() as conn:
            rows = conn.execute("SELECT provider, COUNT(*) AS count FROM ai_runs GROUP BY provider").fetchall()
        data = {row["provider"]: int(row["count"]) for row in rows}
        data["total"] = sum(data.values())
        return data
