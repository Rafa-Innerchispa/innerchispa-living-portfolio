"""Durable SQLite event queue with crash recovery, deduplication, non-depleting Qwen deferral, and traceability."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class LivingLabQueue:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()
        self.recover_interrupted_processing()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                dedupe_key TEXT UNIQUE NOT NULL,
                event_type TEXT NOT NULL,
                project_slug TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS published_pages (
                slug TEXT PRIMARY KEY,
                content_sha256 TEXT NOT NULL,
                title_en TEXT NOT NULL,
                title_es TEXT NOT NULL,
                summary_en TEXT NOT NULL,
                summary_es TEXT NOT NULL,
                family TEXT NOT NULL,
                public_url TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sync_state (
                source TEXT PRIMARY KEY,
                cursor_value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_runs (
                run_id TEXT PRIMARY KEY,
                event_id TEXT,
                action TEXT NOT NULL,
                ok INTEGER NOT NULL,
                detail_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def recover_interrupted_processing(self) -> int:
        """Reset any rows stuck in 'processing' after a crash/restart back to 'pending'."""
        rows = self.conn.execute("SELECT event_id FROM events WHERE status = 'processing'").fetchall()
        if not rows:
            return 0
        now = _now()
        with self.conn:
            for r in rows:
                self.conn.execute(
                    "UPDATE events SET status='pending', last_error='recovered_after_restart', updated_at=? WHERE event_id=?",
                    (now, r["event_id"]),
                )
                self._audit(r["event_id"], "recover_interrupted", True, {"reason": "process_restart"})
        return len(rows)

    def get_sync_cursor(self, source: str) -> str | None:
        row = self.conn.execute("SELECT cursor_value FROM sync_state WHERE source = ?", (source,)).fetchone()
        return str(row["cursor_value"]) if row else None

    def set_sync_cursor(self, source: str, cursor_value: str) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO sync_state (source, cursor_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(source) DO UPDATE SET cursor_value=excluded.cursor_value, updated_at=excluded.updated_at
                """,
                (source, cursor_value, _now()),
            )

    def enqueue(
        self,
        *,
        event_type: str,
        project_slug: str,
        payload: dict[str, Any],
        dedupe_key: str | None = None,
        max_attempts: int = 3,
    ) -> dict[str, Any]:
        payload_hash = _sha256(payload)
        key = dedupe_key or f"{event_type}:{project_slug}:{payload_hash[:16]}"
        existing = self.conn.execute(
            "SELECT event_id, status, payload_sha256 FROM events WHERE dedupe_key = ?",
            (key,),
        ).fetchone()
        if existing:
            return {
                "ok": True,
                "deduplicated": True,
                "event_id": existing["event_id"],
                "status": existing["status"],
            }
        eid = f"evt_{uuid.uuid4().hex[:12]}"
        now = _now()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO events (event_id, dedupe_key, event_type, project_slug, payload_json, payload_sha256, status, attempts, max_attempts, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?)
                """,
                (eid, key, event_type, project_slug, json.dumps(payload, ensure_ascii=False), payload_hash, max_attempts, now, now),
            )
            self._audit(eid, "enqueue", True, {"dedupe_key": key, "event_type": event_type})
        return {"ok": True, "deduplicated": False, "event_id": eid, "status": "pending"}

    def list_actionable(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT * FROM events
            WHERE status IN ('pending', 'deferred_qwen_offline') AND attempts < max_attempts
            ORDER BY created_at ASC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def process_next(
        self,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
        *,
        defer_exceptions: tuple[type[BaseException], ...] = (),
    ) -> dict[str, Any]:
        items = self.list_actionable(limit=1)
        if not items:
            return {"ok": True, "processed": 0, "reason": "queue_empty"}
        row = items[0]
        eid = row["event_id"]
        prev_attempts = int(row["attempts"])
        now = _now()
        with self.conn:
            self.conn.execute(
                "UPDATE events SET status='processing', attempts=?, updated_at=? WHERE event_id=?",
                (prev_attempts + 1, now, eid),
            )
        try:
            payload = json.loads(row["payload_json"])
            res = handler({"event": row, "payload": payload})
            with self.conn:
                self.conn.execute(
                    "UPDATE events SET status='completed', last_error=NULL, updated_at=? WHERE event_id=?",
                    (_now(), eid),
                )
                self._audit(eid, "process_completed", True, res)
            return {"ok": True, "processed": 1, "event_id": eid, "result": res}
        except defer_exceptions as exc:
            # Temporary Qwen unavailability MUST NOT exhaust retry budget
            with self.conn:
                self.conn.execute(
                    "UPDATE events SET status='deferred_qwen_offline', attempts=?, last_error=?, updated_at=? WHERE event_id=?",
                    (prev_attempts, str(exc)[:400], _now(), eid),
                )
                self._audit(eid, "process_deferred", False, {"error": str(exc)[:400], "status": "deferred_qwen_offline"})
            return {"ok": False, "processed": 0, "event_id": eid, "status": "deferred_qwen_offline", "error": str(exc)}
        except Exception as exc:
            new_attempts = prev_attempts + 1
            new_status = "pending" if new_attempts < int(row["max_attempts"]) else "dead_letter"
            with self.conn:
                self.conn.execute(
                    "UPDATE events SET status=?, last_error=?, updated_at=? WHERE event_id=?",
                    (new_status, str(exc)[:400], _now(), eid),
                )
                self._audit(eid, "process_failed", False, {"error": str(exc)[:400], "status": new_status})
            return {"ok": False, "processed": 0, "event_id": eid, "status": new_status, "error": str(exc)}

    def get_published_page(self, slug: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM published_pages WHERE slug = ?", (slug,)).fetchone()
        return dict(row) if row else None

    def upsert_published_page(
        self,
        *,
        slug: str,
        content_sha256: str,
        title_en: str,
        title_es: str,
        summary_en: str,
        summary_es: str,
        family: str,
        public_url: str,
    ) -> dict[str, Any]:
        existing = self.conn.execute(
            "SELECT content_sha256 FROM published_pages WHERE slug = ?",
            (slug,),
        ).fetchone()
        if existing and existing["content_sha256"] == content_sha256:
            return {"ok": True, "changed": False, "slug": slug}
        now = _now()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO published_pages (slug, content_sha256, title_en, title_es, summary_en, summary_es, family, public_url, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    content_sha256=excluded.content_sha256,
                    title_en=excluded.title_en,
                    title_es=excluded.title_es,
                    summary_en=excluded.summary_en,
                    summary_es=excluded.summary_es,
                    family=excluded.family,
                    public_url=excluded.public_url,
                    updated_at=excluded.updated_at
                """,
                (slug, content_sha256, title_en, title_es, summary_en, summary_es, family, public_url, now),
            )
        return {"ok": True, "changed": True, "slug": slug}

    def list_published_pages(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM published_pages ORDER BY updated_at DESC").fetchall()
        return [dict(r) for r in rows]

    def _audit(self, event_id: str | None, action: str, ok: bool, detail: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO audit_runs (run_id, event_id, action, ok, detail_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (f"run_{uuid.uuid4().hex[:12]}", event_id, action, 1 if ok else 0, json.dumps(detail, ensure_ascii=False), _now()),
        )
