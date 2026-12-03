"""One durable first analysis after an explicit model configuration save."""

from __future__ import annotations

import json
import threading
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from rednote_creator.llm import ModelSettings
from rednote_creator.research import ResearchBusy, ResearchService


class AutomaticResearch:
    def __init__(self, research: ResearchService) -> None:
        self.research = research
        self.db = research.db
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.db.conn.executescript("""
            CREATE TABLE IF NOT EXISTS research_auto_activation (
                config_key TEXT PRIMARY KEY, activated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS research_auto (
                owner_id TEXT NOT NULL, config_key TEXT NOT NULL, status TEXT NOT NULL,
                message TEXT NOT NULL, job_id TEXT, PRIMARY KEY(owner_id,config_key));
        """)
        self.db.conn.execute(
            "UPDATE research_auto SET status='failed',message=? WHERE status='dispatching'",
            ("上次提交中断，未自动重发；请手动重试分析",),
        )
        self.db.conn.commit()
        research.automation_status = self.state

    def _key(self) -> str:
        return self.research.settings.read().configuration_key()

    def _owner(self) -> str:
        return str((self.research.creator.owner() or {}).get("creator_id", ""))

    def arm(self) -> dict[str, Any]:
        """Saving twice does not purchase a second analysis for the same configuration."""
        settings = self.research.settings.read()
        if settings.auto_analyze and settings.public()["configured"]:
            with self.db.conn:
                self.db.conn.execute(
                    "INSERT OR IGNORE INTO research_auto_activation VALUES(?,?)",
                    (settings.configuration_key(), datetime.now(UTC).isoformat()),
                )
        return self.state()

    def configure(self, requested: ModelSettings) -> dict[str, Any]:
        with self._lock:
            catalog = self.research.settings.catalog(requested)
            if requested.model not in {item["id"] for item in catalog["models"]}:
                raise ValueError("所选模型不在当前账户可用列表中，请重新选择模型")
            result = self.research.settings.save(requested)
            return {**result, "automation": self.arm(), "balance": catalog.get("balance", [])}

    def state(self) -> dict[str, Any]:
        try:
            settings = self.research.settings.read()
        except ValueError:
            return {"status": "off", "message": "本机模型配置无法读取，请重新选择模型并保存设置"}
        key = settings.configuration_key()
        if (not settings.auto_analyze or not settings.public()["configured"]
                or not self.db.conn.execute(
            "SELECT 1 FROM research_auto_activation WHERE config_key=?", (key,)
        ).fetchone()):
            return {"status": "off", "message": "保存模型设置后，将自动完成首次分析。"}
        owner = self._owner()
        if not owner:
            return {"status": "waiting_account",
                    "message": "模型已就绪，等待连接自己的小红书账号。"}
        row = self.db.conn.execute(
            "SELECT status,message FROM research_auto WHERE owner_id=? AND config_key=?",
            (owner, key),
        ).fetchone()
        if row:
            return {"status": row[0], "message": row[1]}
        return {"status": "preparing", "message": "正在准备少量正文和近30天活跃同行。"}

    def _update(self, status: str, message: str, job_id: str | None = None,
                *, owner: str | None = None, key: str | None = None) -> None:
        with self.db.conn:
            self.db.conn.execute(
                "INSERT OR REPLACE INTO research_auto VALUES(?,?,?,?,?)",
                (owner if owner is not None else self._owner(), key or self._key(),
                 status, message, job_id),
            )

    def attach(self, job: dict[str, Any], *, owner: str | None = None,
               key: str | None = None) -> None:
        row = self.db.conn.execute(
            "SELECT owner_id,data_json FROM research_jobs WHERE id=?", (job["id"],),
        ).fetchone()
        if not row:
            raise ValueError("分析任务不存在，请刷新后重试")
        saved = json.loads(row[1])
        saved_key = saved.get("config_key")
        if (not saved_key or (owner is not None and owner != row[0])
                or (key is not None and key != saved_key)):
            raise ValueError("分析任务与账号或模型配置不一致，请刷新后重试")
        completed_message = (
            "核心定位已生成；同行比较与改稿未通过校验，可手动重试，不会自动再次调用模型。"
            if (saved.get("report") or {}).get("partial") else "首次分析已完成。"
        )
        self._update(
            saved["status"], completed_message if saved["status"] == "complete"
            else saved.get("error") or "模型正在阅读实际正文，完成后会自动展示。",
            job["id"], owner=str(row[0]), key=str(saved_key),
        )

    def tick(self) -> None:
        with self._lock:
            state = self.state()
            if state["status"] in {"off", "waiting_account", "complete", "failed"}:
                return
            owner, key = self._owner(), self._key()
            row = self.db.conn.execute(
                "SELECT job_id FROM research_auto WHERE owner_id=? AND config_key=?",
                (owner, key),
            ).fetchone()
            if row and row[0]:
                job_row = self.db.conn.execute(
                    "SELECT data_json FROM research_jobs WHERE id=? AND owner_id=?",
                    (row[0], owner),
                ).fetchone()
                if job_row:
                    job = json.loads(job_row[0])
                    if job["status"] == "failed":
                        self._update("failed", job.get("error", "分析失败，请手动重试"), row[0],
                                     owner=owner, key=key)
                    else:
                        self.attach(job, owner=owner, key=key)
                else:
                    self._update("failed", "原分析任务不可用，请手动重试。",
                                 owner=owner, key=key)
                return
            snapshot = self.research.state()
            complete_sample = snapshot["ready"] and all(
                post["detail_read"] for post in snapshot["sample"]
            ) and snapshot["coverage"]["peer_creators"] > 0
            if not complete_sample:
                self.research.creator.discover()
                self.research.include_active_peers()
                self.research.prepare(retry_failed=False)
                pending = self.db.conn.execute(
                    "SELECT count(*) FROM xhs_tasks WHERE status IN ('pending','in_progress') "
                    "AND json_extract(payload_json,'$.creator_owner_id')=?", (self._owner(),)
                ).fetchone()[0]
                if pending:
                    self._update(
                        "waiting_evidence", f"正在自动补读作品并核实同行日期，还剩{pending}项。",
                        owner=owner, key=key,
                    )
                    return
                snapshot = self.research.state()
            if not snapshot["ready"]:
                self._update("failed", "正文尚不足：请检查扩展连接和采集结果，补齐后重试分析。",
                             owner=owner, key=key)
                return
            # Reserve before submitting. A crash never silently replays a paid request.
            if owner != self._owner() or key != self._key():
                return
            self._update("dispatching", "正在提交首次正文分析。", owner=owner, key=key)
            try:
                self.attach(self.research.start(expected_owner=owner, expected_config_key=key),
                            owner=owner, key=key)
            except ResearchBusy as exc:
                self._update("waiting_model", str(exc), owner=owner, key=key)
            except ValueError as exc:
                self._update("failed", str(exc), owner=owner, key=key)

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.wait(2):
                with suppress(Exception):
                    self.research.peer_study.advance()
                try:
                    self.tick()
                except Exception:
                    # Keep the service alive without exposing request content or credentials.
                    with suppress(Exception):
                        self._update("failed", "首次分析流程未完成，请查看采集状态后手动重试。")

        self._thread = threading.Thread(target=loop, name="initial-research", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join()
