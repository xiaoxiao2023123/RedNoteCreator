"""Persistent bounded browser jobs with first-result-wins delivery.

The default 60-second interval and one-hour risk cooldown are conservative
product defaults, not claims about a platform's published limits. No bypass
or automatic retry of failed jobs is implemented.
"""

from __future__ import annotations

import json
import math
import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rednote_creator.database import Database


class TaskQueue:
    def __init__(self, db: Database, *, interval_seconds: int = 60) -> None:
        self.db = db
        self.interval_seconds = max(0, interval_seconds)
        self.db.conn.executescript("""
            CREATE TABLE IF NOT EXISTS xhs_tasks (
                id TEXT PRIMARY KEY, type TEXT NOT NULL, payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', result_json TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                claimed_at REAL, completed_at REAL);
            CREATE INDEX IF NOT EXISTS tasks_status ON xhs_tasks(status,created_at);
            CREATE TABLE IF NOT EXISTS task_pacing (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                next_claim_at REAL NOT NULL DEFAULT 0,
                cooldown_until REAL NOT NULL DEFAULT 0);
            INSERT OR IGNORE INTO task_pacing(singleton) VALUES(1);
        """)
        self.db.conn.commit()

    def enqueue_with_id(
        self, task_type: str, payload: dict[str, Any], *, daily_budget: int | None = 20
    ) -> str | None:
        if task_type not in {"search", "creator", "detail"}:
            raise ValueError("Unsupported task type")
        participating = self.db.conn.in_transaction
        if daily_budget is not None:
            today = datetime.now(UTC).date().isoformat()
            count = self.db.conn.execute(
                "SELECT COUNT(*) FROM xhs_tasks WHERE type=? AND created_at>=?", (task_type, today)
            ).fetchone()[0]
            if count >= daily_budget:
                return None
        task_id = str(uuid.uuid4())
        self.db.conn.execute(
            "INSERT INTO xhs_tasks(id,type,payload_json) VALUES(?,?,?)",
            (task_id, task_type, json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )
        if not participating:
            self.db.conn.commit()
        return task_id

    def delay(self) -> int:
        row = self.db.conn.execute("SELECT * FROM task_pacing WHERE singleton=1").fetchone()
        deadline = max(float(row["next_claim_at"]), float(row["cooldown_until"]))
        return max(0, math.ceil(deadline - time.time()))

    def next_pending(self, owner_id: str, *, allow_detail: bool = True) -> dict[str, Any] | None:
        if not owner_id:
            return None
        now = time.time()
        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")
            # A lost browser tab must not leave work running forever. Five minutes
            # is a generous browser lease, not a platform request-rate threshold.
            self.db.conn.execute(
                "UPDATE xhs_tasks SET status='failed',completed_at=?,result_json=? "
                "WHERE status='in_progress' AND claimed_at<? AND result_json IS NULL",
                (
                    now,
                    json.dumps({"status": "failed", "error": "browser_lease_expired"}),
                    now - 300,
                ),
            )
            if self.delay():
                return None
            row = self.db.conn.execute(
                "SELECT * FROM xhs_tasks WHERE status='pending' "
                "AND json_extract(payload_json,'$.creator_owner_id')=? "
                "AND (? OR type!='detail') "
                "ORDER BY created_at,rowid LIMIT 1",
                (owner_id, allow_detail),
            ).fetchone()
            if row is None:
                return None
            self.db.conn.execute(
                "UPDATE xhs_tasks SET status='in_progress',claimed_at=? WHERE id=?",
                (now, row["id"]),
            )
            self.db.conn.execute(
                "UPDATE task_pacing SET next_claim_at=? WHERE singleton=1",
                (now + self.interval_seconds,),
            )
            return {"id": row["id"], "type": row["type"], **json.loads(row["payload_json"])}

    def stage_result(self, payload: dict[str, Any], owner_id: str) -> tuple[dict[str, Any], bool]:
        """Persist the first terminal payload before ingestion; retries reuse it."""
        task_id = payload["task_id"]
        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")
            row = self.db.conn.execute("SELECT * FROM xhs_tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown task_id")
            if row["status"] in {"completed", "failed"}:
                return {}, True
            if json.loads(row["payload_json"]).get("creator_owner_id") != owner_id:
                self.db.conn.execute(
                    "UPDATE xhs_tasks SET status='failed',completed_at=?,result_json=? WHERE id=?",
                    (
                        time.time(),
                        json.dumps({"status": "failed", "error": "owner_changed"}),
                        task_id,
                    ),
                )
                return {}, True
            if row["status"] != "in_progress":
                raise ValueError("Task must be claimed before returning a result")
            if row["result_json"]:
                return json.loads(row["result_json"]), False
            if row["type"] == "detail" and payload["status"] == "ok":
                task = json.loads(row["payload_json"])
                notes = payload.get("notes", [])
                if len(notes) != 1 or any(
                    note.get("note_id") != task.get("note_id")
                    or note.get("creator_id") != task.get("creator_id")
                    or not note.get("detail_read")
                    for note in notes
                ):
                    payload = {
                        "task_id": task_id, "status": "failed",
                        "error": "detail_identity_or_evidence_mismatch", "notes": [],
                    }
            self.db.conn.execute(
                "UPDATE xhs_tasks SET result_json=? WHERE id=?",
                (json.dumps(payload, ensure_ascii=False, sort_keys=True), task_id),
            )
            return payload, False

    def reject_evidence(self, task_id: str) -> None:
        """A permanent identity conflict must not poison the browser's outbox."""
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE xhs_tasks SET status='failed',completed_at=?,result_json=? "
                "WHERE id=? AND status='in_progress'",
                (time.time(), json.dumps({"status": "failed", "notes": [],
                 "error": "采集结果的作品作者冲突，已停止该任务"}), task_id),
            )

    def complete(self, task_id: str, result_status: str) -> None:
        status = "completed" if result_status in {"ok", "empty"} else "failed"
        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")
            self.db.conn.execute(
                "UPDATE xhs_tasks SET status=?,completed_at=? WHERE id=? AND status='in_progress'",
                (status, time.time(), task_id),
            )
            if result_status == "rate_limited":
                self.db.conn.execute(
                    "UPDATE task_pacing SET cooldown_until=MAX(cooldown_until,?) WHERE singleton=1",
                    (time.time() + 3600,),
                )
