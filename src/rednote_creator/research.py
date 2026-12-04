"""Representative reading, bounded browser jobs, and explicit cached model runs."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any, Literal

from rednote_creator.activity import peer_activity
from rednote_creator.llm import ModelClient, ModelError, ModelSettings, SettingsStore
from rednote_creator.peer_study import PeerStudy, current_study
from rednote_creator.positioning import (
    build_core_positioning,
    build_positioning_sources,
    build_publication,
)
from rednote_creator.research_schema import (
    SYSTEM_PROMPT,
    ResearchReport,
    latest_source_ids,
    validate_positioning,
    validate_report,
    validation_diagnostics,
)
from rednote_creator.sampling import (
    MAX_PEER_SAMPLES,
    RECENT_OWN_LIMIT,
    latest_own_posts,
    sample_posts,
    select_own_posts,
    title_overview,
)
from rednote_creator.service import CreatorService

PROMPT_VERSION = "8"


class ResearchBusy(ValueError):
    """An existing paid request must finish before another can be submitted."""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _has_body(post: dict[str, Any]) -> bool:
    return bool(post.get("detail_read") and post.get("body"))


class ResearchService:
    def __init__(self, creator: CreatorService, settings: SettingsStore) -> None:
        self.creator = creator
        self.db = creator.db
        self.settings = settings
        self.automation_status: Callable[[], dict[str, Any]] = lambda: {
            "status": "off", "message": "保存模型设置后自动开始首次分析。",
        }
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="research")
        self.peer_study = PeerStudy(creator, settings, self._executor)
        self.db.conn.executescript("""
            CREATE TABLE IF NOT EXISTS research_selection (
                owner_id TEXT PRIMARY KEY, strategy TEXT NOT NULL, note_ids_json TEXT);
            CREATE TABLE IF NOT EXISTS research_jobs (
                id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                status TEXT NOT NULL, data_json TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS research_owner ON research_jobs(owner_id, fingerprint);
        """)
        columns = {row[1] for row in self.db.conn.execute("PRAGMA table_info(research_selection)")}
        if "note_ids_json" not in columns:
            self.db.conn.execute("ALTER TABLE research_selection ADD COLUMN note_ids_json TEXT")
        # A process restart never silently resends a billable request.
        self.db.conn.execute(
            "UPDATE research_jobs SET status='failed',data_json=json_set("
            "data_json,'$.status','failed','$.error',?) WHERE status='running'",
            ("服务已重启，未自动重试模型请求；请手动重新生成",),
        )
        self.db.conn.commit()

    def close(self) -> None:
        self._executor.shutdown(wait=True)

    def strategy(self) -> str:
        owner = self.creator.owner() or {}
        row = self.db.conn.execute(
            "SELECT strategy FROM research_selection WHERE owner_id=?",
            (owner.get("creator_id", ""),),
        ).fetchone()
        return str(row[0]) if row else "representative"

    def select(self, strategy: Literal["representative", "recent"]) -> dict[str, Any]:
        owner = self.creator.owner()
        if not owner:
            raise ValueError("请先连接自己的账号")
        with self.db.conn:
            self.db.conn.execute(
                "INSERT OR REPLACE INTO research_selection(owner_id,strategy) VALUES(?,?)",
                (owner["creator_id"], strategy),
            )
            self._freeze(self.sample(), strategy)
        return self.state()

    def sample(self) -> list[dict[str, Any]]:
        owner, own, peers, _ = self.creator._data()
        peers = self._positioning_peers(peers)
        profiles = {p["creator_id"]: p for p in self.creator._rows("creator_profiles")}
        row = self.db.conn.execute(
            "SELECT note_ids_json FROM research_selection WHERE owner_id=?",
            ((owner or {}).get("creator_id", ""),),
        ).fetchone()
        if row and row[0]:
            indexed = {post["note_id"]: post for post in own + [
                post for items in peers.values() for post in items
            ]}
            selected: list[dict[str, Any]] = []
            for note_id in json.loads(row[0]):
                if note_id not in indexed:
                    continue
                post = indexed[note_id]
                if (post["creator_id"] != (owner or {}).get("creator_id")
                        and peer_activity(peers.get(post["creator_id"], []))["activity"]
                        != "active"):
                    continue
                selected.append({
                    **post, "source_id": f"S{len(selected) + 1}",
                    "role": "own" if post["creator_id"] == (owner or {}).get("creator_id")
                    else "peer",
                    "creator_name": post.get("creator_name") or profiles.get(
                        post["creator_id"], {}
                    ).get("display_name", post["creator_id"]),
                })
            # Positioning reads a broader sample; revisions still target only the latest two.
            combined = select_own_posts(
                own, self.strategy(), [p["note_id"] for p in selected if p["role"] == "own"]
            )
            combined += [p for p in selected if p["role"] == "peer"][:MAX_PEER_SAMPLES]
            return [{**p, "source_id": f"S{i+1}",
                     "role": "own" if p["creator_id"] == (owner or {}).get("creator_id")
                     else "peer", "creator_name": p.get("creator_name") or profiles.get(
                         p["creator_id"], {}).get("display_name", p["creator_id"])}
                    for i, p in enumerate(combined)]
        return sample_posts(owner, own, peers, profiles, self.strategy())

    def _positioning_peers(
        self, peers: dict[str, list[dict[str, Any]]],
    ) -> dict[str, list[dict[str, Any]]]:
        core = build_core_positioning(self.creator)
        study = current_study(self.creator, core)
        if study.get("candidates"):
            return {
                item["creator_id"]: peers[item["creator_id"]] for item in study["candidates"][:2]
                if item["creator_id"] in peers
            }
        if core["status"] == "ready":
            return peers
        # Bootstrap our own positioning without fetching or waiting on historical candidates.
        return {creator: readable for creator, posts in peers.items()
                if (readable := [post for post in posts if _has_body(post)])}

    def include_active_peers(self) -> None:
        """Before generation, fill peer slots confirmed by the bounded activity probes."""
        selected = self.sample()
        peer_ids = {p["creator_id"] for p in selected if p["role"] == "peer"}
        if len(peer_ids) >= 2:
            return
        owner, own, peers, _ = self.creator._data()
        peers = self._positioning_peers(peers)
        profiles = {p["creator_id"]: p for p in self.creator._rows("creator_profiles")}
        fresh = sample_posts(owner, own, peers, profiles, self.strategy())
        new_ids = list(dict.fromkeys(
            p["creator_id"] for p in fresh
            if p["role"] == "peer" and p["creator_id"] not in peer_ids
        ))[:2 - len(peer_ids)]
        additions = [p for p in fresh if p["role"] == "peer" and p["creator_id"] in new_ids]
        if additions and any(p["role"] == "own" for p in selected):
            with self.db.conn:
                self._freeze(selected + additions, self.strategy())

    def _freeze(self, sample: list[dict[str, Any]], strategy: str) -> None:
        if not sample:
            return
        owner = self.creator.owner() or {}
        self.db.conn.execute(
            "INSERT OR REPLACE INTO research_selection VALUES(?,?,?)",
            (owner["creator_id"], strategy, _json([post["note_id"] for post in sample])),
        )

    def pack(self, sample: list[dict[str, Any]]) -> dict[str, Any]:
        owner = self.creator.owner() or {}
        _, own, _, _ = self.creator._data()
        target_ids = [post["note_id"] for post in latest_own_posts(own)]
        indexed = {post["note_id"]: post["source_id"] for post in sample if post["role"] == "own"}
        if any(note_id not in indexed for note_id in target_ids):
            raise ValueError("最新稿件尚未进入研究样本，请重新准备资料")
        revision_ids = [indexed[note_id] for note_id in target_ids]
        peer_ids = {post["creator_id"] for post in sample if post["role"] == "peer"}
        return {
            "goal": str(owner.get("goal", ""))[:2000],
            "strategy": self.strategy(), "prompt_version": PROMPT_VERSION,
            "latest_source_id": revision_ids[0] if revision_ids else "",
            "revision_source_ids": revision_ids,
            "revision_scope": "已采集账号历史中真实发布日期最新的最多两篇；未知日期不冒充最新",
            "positioning_scope": "最近五篇正文与按历史标题分组补充的代表作；综合定位，非逐篇罗列",
            "title_overview": title_overview(own, sample),
            "publication": build_publication(sample),
            "account_publication": build_publication(own),
            "candidate_selection": "候选可能来自历史召回；须阅读正文后确认同定位、写法参照或不可比",
            "peer_profiles": [{"creator_id": p["creator_id"],
                               "display_name": str(p.get("display_name", ""))[:200],
                               "bio": str(p.get("bio", ""))[:1000]}
                              for p in self.creator._rows("creator_profiles")
                              if p["creator_id"] in peer_ids],
            "scope": "只分析抽样标题/正文；没有图片、视频、点赞者或曝光数据",
            "peer_window_days": 30,
            "creator_bio": str(owner.get("bio", ""))[:1500],
            "posts": [{
                "source_id": post["source_id"], "note_id": post["note_id"], "role": post["role"],
                "creator_id": post["creator_id"], "creator_name": post["creator_name"],
                "title": post.get("title", "")[:1000],
                "body": post.get("body", "")[:5000] if _has_body(post) else "",
                "body_truncated": _has_body(post) and len(post.get("body", "")) > 5000,
                "content_type": post.get("content_type", "unknown"),
                "published_at": post.get("published_at"),
                "sample_reason": post.get("sample_reason", "同行正文参考"),
                "title_group": post.get("title_group", ""),
                "detail_read": bool(post.get("detail_read")),
                "tags": post.get("tags", [])[:15],
            } for post in sample],
            "output_schema": ResearchReport.model_json_schema(),
        }

    def _fingerprint(self, pack: dict[str, Any], settings: ModelSettings) -> str:
        own_ids = {(post["creator_id"], post["note_id"]) for post in pack["posts"]
                   if post["role"] == "own"}
        own_sources = [post for post in self.creator._rows("creator_posts")
                       if (post["creator_id"], post["note_id"]) in own_ids]
        # The model still receives at most 5000 characters, but core freshness hashes full text.
        hashes = {source["note_id"]: source["body_hash"]
                  for source in build_positioning_sources(own_sources)}
        identity = {"pack": pack, "model": settings.model, "provider": settings.provider,
                    "base_url": settings.base_url, "own_body_hashes": hashes}
        return hashlib.sha256(_json(identity).encode()).hexdigest()

    def state(self) -> dict[str, Any]:
        # Keep samples, title coverage and cached reports in one account read snapshot.
        if self.db.conn.in_transaction:
            return self._state()
        with self.db.conn:
            self.db.conn.execute("BEGIN")
            return self._state()

    def _state(self) -> dict[str, Any]:
        sample = self.sample()
        owner = self.creator.owner() or {}
        own = [post for post in sample if post["role"] == "own"]
        peers = [post for post in sample if post["role"] == "peer"]
        own_bodies = sum(_has_body(post) for post in own)
        own_details = sum(bool(post.get("detail_read")) for post in own)
        required_bodies = min(RECENT_OWN_LIMIT, len(own))
        peer_bodies = sum(_has_body(post) for post in peers)
        peer_ids = {post["creator_id"] for post in peers}
        peer_read = {post["creator_id"] for post in peers if _has_body(post)}
        revision_ids = latest_source_ids(own)
        ready = bool(
            own and own_bodies >= required_bodies and own_details == len(own)
            and peer_read == peer_ids
        )
        settings_error = ""
        try:
            settings = self.settings.read()
        except ValueError:
            # Reading reports must survive a damaged config; generation still uses strict read().
            key = ""
            settings_error = "本机模型配置无法读取，请重新选择模型并保存设置"
        else:
            key = self._fingerprint(self.pack(sample), settings)
        row = self.db.conn.execute(
            "SELECT data_json,fingerprint FROM research_jobs WHERE owner_id=? "
            "AND (fingerprint=? OR status IN ('running','complete')) "
            "ORDER BY (status='running') DESC,(fingerprint=?) DESC,rowid DESC LIMIT 1",
            (owner.get("creator_id", ""), key, key),
        ).fetchone()
        job = {**json.loads(row[0]), "stale": row[1] != key} if row else None
        if job and job.get("report") and job["report"].get("prompt_version") != PROMPT_VERSION:
            old = job["report"]
            old["legacy_format"] = True
            old.setdefault("revisions", [old["latest"]] if old.get("latest") else [])
        if settings_error:
            message = settings_error
        elif not own:
            message = "先连接账号并浏览自己的主页，以便挑选少量代表作品。"
        elif not ready:
            message = (
                f"定位样本尚未就绪：自己{len(own)}篇中{own_details}篇已核实详情、"
                f"{own_bodies}篇有正文，至少需要{required_bodies}篇正文且全部核实详情；"
                "每个同行至少需要一篇正文。改稿仍只针对最近两篇。"
            )
        elif not peers:
            message = "可以先分析自己的正文；尚无近30天发布已确认且可比较的同行样本。"
        else:
            message = "已有正文可进行模型分析；未读正文和视频内容会列为证据缺口。"
        core = build_core_positioning(self.creator)
        return {
            "owner_id": owner.get("creator_id"),
            "strategy": self.strategy(), "ready": ready, "message": message,
            "settings_error": settings_error,
            "revision_source_ids": revision_ids, "prompt_version": PROMPT_VERSION,
            "title_overview": title_overview(self.creator._data()[1], sample),
            "core_positioning": core,
            "peer_study": current_study(self.creator, core),
            "coverage": {"own_posts": len(own), "own_bodies": own_bodies,
                         "own_required_bodies": required_bodies, "own_details": own_details,
                         "peer_posts": len(peers), "peer_bodies": peer_bodies,
                         "peer_creators": len(peer_ids)},
            "sample": [{
                **{key: post.get(key, "") for key in (
                    "source_id", "role", "creator_id", "creator_name", "note_id", "title",
                    "sample_reason", "title_group", "title_group_id",
                )},
                "url": post.get("url", ""),
                "has_body": _has_body(post),
                "detail_read": bool(post.get("detail_read")),
            } for post in sample],
            "job": job,
            "automation": self.automation_status(),
        }

    def prepare(self, *, retry_failed: bool = True) -> dict[str, Any]:
        owner = self.creator.owner()
        if not owner:
            raise ValueError("请先连接自己的账号")
        tasks = []
        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")
            sample = self.sample()
            self._freeze(sample, self.strategy())
            peers_allowed = build_core_positioning(self.creator)["status"] == "ready"
            for post in sample:
                if post["role"] == "peer" and not peers_allowed:
                    continue
                if post.get("detail_read") or not post.get("url"):
                    continue
                payload = {
                    "note_id": post["note_id"], "creator_id": post["creator_id"],
                    "note_url": post["url"], "creator_owner_id": owner["creator_id"],
                    "creator_studio": True,
                }
                key = hashlib.sha256(_json(["detail", owner["creator_id"], post["note_id"]])
                                     .encode()).hexdigest()
                old = self.db.conn.execute(
                    "SELECT t.status FROM creator_collection c JOIN xhs_tasks t ON t.id=c.task_id "
                    "WHERE c.job_key=?", (key,),
                ).fetchone()
                if old and (old[0] in {"pending", "in_progress"} or not retry_failed):
                    continue
                task_id = self.creator.queue.enqueue_with_id("detail", payload, daily_budget=14)
                if task_id:
                    tasks.append(task_id)
                    self.db.conn.execute(
                        "INSERT OR REPLACE INTO creator_collection VALUES(?,?,?)",
                        (key, task_id, datetime.now(UTC).isoformat()),
                    )
        return {
            "queued": len(tasks), "task_ids": tasks,
            "message": (f"已安排 {len(tasks)} 篇正文补读，保持小红书扩展在线；每篇至少间隔60秒。"
                        if tasks else "没有新增任务：正文已读取、任务已排队或今日补读额度已用完。"),
        }

    def start(self, *, expected_owner: str | None = None,
              expected_config_key: str | None = None) -> dict[str, Any]:
        with self._lock, self.db.conn:
            # Keep account selection, evidence snapshot, and job reservation atomic.
            self.db.conn.execute("BEGIN IMMEDIATE")
            if expected_owner and (self.creator.owner() or {}).get("creator_id") != expected_owner:
                raise ValueError("账号已切换，请等待当前账号准备完成")
            state = self.state()
            if not state["ready"]:
                raise ValueError(state["message"])
            settings = self.settings.read()
            if expected_config_key and settings.configuration_key() != expected_config_key:
                raise ValueError("模型配置已切换，请等待当前配置准备完成")
            if not settings.public()["configured"]:
                raise ValueError("请先配置模型服务")
            if (state["job"] and not state["job"]["stale"]
                    and state["job"]["status"] in {"running", "complete"}
                    and not (state["job"].get("report") or {}).get("partial")):
                job = dict(state["job"])
                # Upgrade cached jobs with the identity proven by their matching fingerprint.
                job.update(owner_id=(self.creator.owner() or {})["creator_id"],
                           config_key=settings.configuration_key())
                self.db.conn.execute(
                    "UPDATE research_jobs SET data_json=? WHERE id=?", (_json(job), job["id"]),
                )
                return job
            if self.db.conn.execute(
                "SELECT 1 FROM research_jobs WHERE status='running' LIMIT 1"
            ).fetchone():
                raise ResearchBusy("已有一份模型报告正在生成，完成后将继续当前分析。")
            owner = self.creator.owner() or {}
            sample = self.sample()
            pack = self.pack(sample)
            job = {
                "id": str(uuid.uuid4()), "status": "running", "error": "", "report": None,
                "created_at": datetime.now(UTC).isoformat(), "model": settings.model,
                "provider": settings.provider, "usage": {}, "prompt_version": PROMPT_VERSION,
                "validation_errors": [],
                "owner_id": owner["creator_id"], "config_key": settings.configuration_key(),
            }
            with self.db.conn:
                self._freeze(sample, self.strategy())
                self.db.conn.execute(
                    "INSERT INTO research_jobs VALUES(?,?,?,?,?)",
                    (job["id"], owner["creator_id"], self._fingerprint(pack, settings),
                     "running", _json(job)),
                )
            self._executor.submit(self._run, job.copy(), settings, pack, sample)
            return job

    def _run(self, job: dict[str, Any], settings: ModelSettings, pack: dict[str, Any],
             sample: list[dict[str, Any]]) -> None:
        try:
            raw, usage = ModelClient(settings).generate(SYSTEM_PROMPT, pack)
            job["usage"] = usage
            try:
                report = validate_report(raw, pack["posts"], pack["revision_source_ids"])
            except ValueError as exc:
                job["validation_errors"] = validation_diagnostics(exc)
                try:
                    # Independent sections cannot erase a sound account conclusion.
                    # Still fail closed for invalid core fields or unexpected root data.
                    if not all(
                        item["loc"] and item["loc"][0] in {
                            "own_content", "peers", "revisions", "limitations",
                        } for item in job["validation_errors"]
                    ):
                        raise exc
                    report = {
                        **validate_positioning(raw, pack["posts"]),
                        "partial": True, "own_content": [], "peers": [], "revisions": [],
                        "latest": None,
                        "limitations": [
                            "核心定位与检索计划已独立通过结构和原文引用校验；"
                            "同行比较与改稿未通过校验，本次不展示，需手动重试。",
                        ],
                    }
                except ValueError as core_exc:
                    raise ModelError(
                        "模型报告结构或原文引用校验未通过，未展示不可靠结论；可手动重试"
                    ) from core_exc
            report.update({
                "prompt_version": PROMPT_VERSION, "legacy_format": False,
                "title_overview": pack["title_overview"],
                "publication": pack["publication"],
                "positioning_sources": build_positioning_sources(sample),
                "sources": [{
                    "source_id": post["source_id"], "title": post["title"],
                    "note_id": post["note_id"], "published_at": post.get("published_at"),
                    "creator_name": post["creator_name"], "role": post["role"],
                    "sample_reason": post.get("sample_reason", "同行正文参考"),
                    "title_group": post.get("title_group", ""),
                    # Keep the local evidence link usable. URLs and their access
                    # parameters are never part of the outbound model pack.
                    "url": post.get("url", ""),
                } for post in sample],
                "generated_at": datetime.now(UTC).isoformat(),
                "model": settings.model, "provider": settings.provider, "usage": usage,
            })
            report["limitations"].extend([
                "只研究所选少量作品；没有分析图片、视频声音或完整账号历史。",
                "历史标题分组只用于选样，标题覆盖不等于已阅读所有正文；近期状态不等于长期定位。",
                "未提供点赞者或曝光数据；受众描述均为待验证的内容兴趣假设。",
                "只改已采集账号历史中真实日期最新的最多两篇；新稿需先被采集，未知日期不冒充最新。",
            ])
            missing = [post["source_id"] for post in pack["posts"] if not post["body"]]
            if not any(post["role"] == "peer" for post in pack["posts"]):
                report["limitations"].append(
                    "本次尚无近30天活跃且正文已验证的同行样本；没有生成虚构同行比较。"
                )
            if missing:
                report["limitations"].append("这些样本只有标题，无正文：" + "、".join(missing))
            if any(post["body_truncated"] for post in pack["posts"]):
                report["limitations"].append("较长正文仅使用前5000字符。")
            if sample and not any(post.get("published_at") for post in sample
                                  if post["role"] == "own"):
                report["limitations"].append("发布时间未知，仅提供定位研究，不生成冒充最新稿的改稿。")
            job.update(status="complete", report=report, error="")
            if not report.get("partial"):
                job["validation_errors"] = []
        except ModelError as exc:
            job.update(status="failed", error=str(exc))
        except Exception:
            # Never expose raw model output or sensitive exception details.
            job.update(status="failed", error="分析未完成；请检查模型设置后手动重试")
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE research_jobs SET status=?,data_json=? WHERE id=?",
                (job["status"], _json(job), job["id"]),
            )
