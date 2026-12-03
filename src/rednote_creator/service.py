"""Creator storage and bounded collection planning on the local browser queue."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from rednote_creator import activity, peer_comparison
from rednote_creator.activity import publication_time
from rednote_creator.analysis import (
    audience,
    compare_peers,
    draft_advice,
    profile,
)
from rednote_creator.models import CreatorPost, CreatorProfile, Draft, IngestBatch
from rednote_creator.positioning import build_core_positioning

if TYPE_CHECKING:
    from rednote_creator.database import Database

logger = logging.getLogger(__name__)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class CreatorService:
    """Single local creator workspace; identities never depend on display names."""

    def __init__(self, db: Database) -> None:
        from rednote_creator.queue import TaskQueue

        self.db = db
        self.db.conn.executescript("""
            CREATE TABLE IF NOT EXISTS creator_workspace (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), owner_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS creator_profiles (
                creator_id TEXT PRIMARY KEY, data_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS creator_posts (
                note_id TEXT PRIMARY KEY, creator_id TEXT NOT NULL, data_json TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS creator_posts_author ON creator_posts(creator_id);
            CREATE TABLE IF NOT EXISTS creator_interactions (
                event_id TEXT PRIMARY KEY, note_id TEXT NOT NULL, data_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS creator_collection (
                job_key TEXT PRIMARY KEY, task_id TEXT NOT NULL, queued_at TEXT NOT NULL);
        """)
        peer_comparison.initialize(self)
        self.db.conn.commit()
        self.queue = TaskQueue(db)

    def _rows(self, table: str) -> list[dict[str, Any]]:
        # The table name is internal, never user input.
        return [
            json.loads(row["data_json"])
            for row in self.db.conn.execute(
                f"SELECT data_json FROM {table} ORDER BY rowid"
            ).fetchall()
        ]

    def owner(self) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT p.data_json FROM creator_workspace w JOIN creator_profiles p "
            "ON p.creator_id=w.owner_id WHERE w.singleton=1"
        ).fetchone()
        return json.loads(row[0]) if row else None

    def setup(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Explicit setup may switch accounts; automatic ingestion never does."""
        owner = CreatorProfile.model_validate(payload)
        if not owner.profile_url:
            owner.profile_url = f"https://www.xiaohongshu.com/user/profile/{owner.creator_id}"
        path_id = urlsplit(owner.profile_url).path.rstrip("/").split("/")[-1]
        if path_id != owner.creator_id or "/user/profile/" not in owner.profile_url:
            raise ValueError("主页链接与 creator_id 不一致，请使用用户主页 ID，而非小红书号")
        self._save_profile(owner.model_dump(mode="json"))
        if "goal" in payload:
            # Explicit setup may clear a goal; sparse page observations may not.
            stored = self.db.conn.execute(
                "SELECT data_json FROM creator_profiles WHERE creator_id=?", (owner.creator_id,)
            ).fetchone()
            record = json.loads(stored[0])
            record["goal"] = owner.goal
            self.db.conn.execute(
                "UPDATE creator_profiles SET data_json=? WHERE creator_id=?",
                (_json(record), owner.creator_id),
            )
        self.db.conn.execute(
            "INSERT OR REPLACE INTO creator_workspace VALUES(1,?)", (owner.creator_id,)
        )
        self.db.conn.commit()
        self.discover()
        return self.state()

    def _save_profile(self, record: dict[str, Any]) -> None:
        row = self.db.conn.execute(
            "SELECT data_json FROM creator_profiles WHERE creator_id=?", (record["creator_id"],)
        ).fetchone()
        existing = json.loads(row[0]) if row else {}
        existing.update(
            {key: value for key, value in record.items() if value not in (None, "", [])}
        )
        self.db.conn.execute(
            "INSERT OR REPLACE INTO creator_profiles VALUES(?,?)",
            (record["creator_id"], _json(existing)),
        )

    def ingest(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate the whole batch, then atomically upsert public evidence."""
        batch = IngestBatch.model_validate(payload)
        observed_at = datetime.now(UTC).isoformat()
        post_count = interaction_count = 0
        with self.db.conn:
            if batch.profile:
                self._save_profile(batch.profile.model_dump(mode="json"))
                if batch.profile.is_self and self.owner() is None:
                    self.db.conn.execute(
                        "INSERT INTO creator_workspace VALUES(1,?)", (batch.profile.creator_id,)
                    )
            owner_id = (self.owner() or {}).get("creator_id", "")
            for post in batch.posts:
                record = post.model_dump(mode="json")
                peer_comparison.record_observation(self, owner_id, record, observed_at)
                old = self.db.conn.execute(
                    "SELECT creator_id,data_json FROM creator_posts WHERE note_id=?",
                    (post.note_id,),
                ).fetchone()
                if old and old["creator_id"] != post.creator_id:
                    raise ValueError("同一作品的作者 ID 不可变更")
                previous = json.loads(old["data_json"]) if old else {}
                if record.get("detail_read"):
                    # Text and its provenance must travel together. A real empty
                    # caption also replaces an older feed-card summary.
                    previous["body"] = record["body"]
                    previous["detail_read"] = True
                elif previous.get("detail_read"):
                    record["body"] = previous.get("body", "")
                elif len(record["body"]) < len(previous.get("body", "")):
                    record["body"] = previous["body"]
                # Sparse feed cards must not erase detail-page text or known time.
                previous.update(
                    {
                        key: value
                        for key, value in record.items()
                        if value not in (None, "", [])
                        and not (key == "content_type" and value == "unknown")
                        and not (key == "detail_read" and not value)
                    }
                )
                for key, value in record.items():
                    previous.setdefault(key, value)
                self.db.conn.execute(
                    "INSERT OR REPLACE INTO creator_posts VALUES(?,?,?)",
                    (post.note_id, post.creator_id, _json(previous)),
                )
                self._save_profile(
                    {"creator_id": post.creator_id, "display_name": post.creator_name}
                )
                post_count += 1
            for interaction in batch.interactions:
                record = interaction.model_dump(mode="json")
                identity = {
                    key: record[key]
                    for key in ("note_id", "actor_id", "kind", "occurred_at", "text")
                }
                event_id = (
                    interaction.event_id or hashlib.sha256(_json(identity).encode()).hexdigest()
                )
                record["event_id"] = event_id
                old_event = self.db.conn.execute(
                    "SELECT data_json FROM creator_interactions WHERE event_id=?", (event_id,)
                ).fetchone()
                if old_event:
                    previous_event = json.loads(old_event[0])
                    if any(
                        previous_event[key] != record[key]
                        for key in ("note_id", "actor_id", "kind")
                    ):
                        raise ValueError("同一互动的作品、用户和行为类型不可变更")
                    for key in ("occurred_at", "text", "actor_name", "actor_bio"):
                        if not previous_event.get(key) and record.get(key):
                            previous_event[key] = record[key]
                    self.db.conn.execute(
                        "UPDATE creator_interactions SET data_json=? WHERE event_id=?",
                        (_json(previous_event), event_id),
                    )
                    continue
                cursor = self.db.conn.execute(
                    "INSERT OR IGNORE INTO creator_interactions VALUES(?,?,?)",
                    (event_id, interaction.note_id, _json(record)),
                )
                interaction_count += cursor.rowcount
            peer_comparison.trim_history(self, owner_id, observed_at)
        planned = self.discover()
        return {
            "ok": True,
            "posts": post_count,
            "interactions": interaction_count,
            "collection": planned,
        }

    def ingest_discovered_notes(
        self, notes: list[dict[str, Any]], source_url: str = ""
    ) -> dict[str, Any]:
        """Adapt public task cards; records without an author ID are explicitly skipped."""
        accepted: list[dict[str, Any]] = []
        rejected = 0
        for note in notes[:300]:
            try:
                url = str(note.get("url") or "")
                match = re.search(
                    r"/(?:explore|discovery/item|search_result)/([a-zA-Z0-9_-]+)", url
                )
                raw_author = note.get("user")
                author = raw_author if isinstance(raw_author, dict) else {}
                record = dict(note)
                record.update(
                    {
                        "note_id": str(
                            note.get("note_id") or note.get("id") or (match[1] if match else "")
                        ),
                        "creator_id": str(
                            note.get("creator_id")
                            or note.get("author_id")
                            or note.get("user_id")
                            or author.get("user_id")
                            or author.get("userId")
                            or ""
                        ),
                        "creator_name": str(
                            note.get("creator_name")
                            or note.get("author")
                            or author.get("nickname")
                            or ""
                        ),
                        "body": str(
                            note.get("body") or note.get("description") or note.get("desc") or ""
                        ),
                    }
                )
                if record.get("published_at") == "":
                    record["published_at"] = None
                accepted.append(CreatorPost.model_validate(record).model_dump(mode="json"))
            except (ValidationError, ValueError, TypeError):
                rejected += 1
        if rejected:
            logger.warning(
                "Creator collection skipped %d cards with missing or invalid evidence", rejected
            )
        result = self.ingest({"posts": accepted, "source_url": source_url})
        result["skipped"] = rejected
        return result

    def _data(
        self,
    ) -> tuple[
        dict[str, Any] | None,
        list[dict[str, Any]],
        dict[str, list[dict[str, Any]]],
        list[dict[str, Any]],
    ]:
        owner = self.owner()
        owner_id = owner["creator_id"] if owner else ""
        own, peers = [], defaultdict(list)
        for post in self._rows("creator_posts"):
            if post["creator_id"] == owner_id:
                own.append(post)
            else:
                peers[post["creator_id"]].append(post)
        own.sort(
            key=lambda post: (
                datetime.fromisoformat(post["published_at"])
                if post.get("published_at")
                else datetime.min.replace(tzinfo=UTC),
                post["note_id"],
            ),
            reverse=True,
        )
        own_ids = {post["note_id"] for post in own}
        interactions = [
            event for event in self._rows("creator_interactions") if event["note_id"] in own_ids
        ]
        return owner, own, dict(peers), interactions

    def report(self) -> dict[str, Any]:
        """Analyze only the selected author's works and their actual interactions."""
        owner, own, peers, interactions = self._data()
        portrait = profile(own)
        profiles = {item["creator_id"]: item for item in self._rows("creator_profiles")}
        for interaction in interactions:
            actor = profiles.get(interaction["actor_id"], {})
            if not interaction.get("actor_bio"):
                interaction["actor_bio"] = actor.get("bio", "")
            if not interaction.get("actor_name"):
                interaction["actor_name"] = actor.get("display_name", "")
        known = [post for post in own if post.get("published_at")]
        latest = (
            max(known, key=lambda post: datetime.fromisoformat(post["published_at"]))
            if known
            else None
        )
        candidates = compare_peers(portrait, peers, profiles)
        comparisons = [peer for peer in candidates if peer["activity"] == "active"]
        guidance = []
        if latest:
            advice = draft_advice(
                latest["title"], latest["body"], portrait, own, (owner or {}).get("goal", "")
            )
            guidance = advice["suggestions"]
        if comparisons:
            guidance.append(
                {
                    "title": "选择一个有共同线索的作品进行结构对照",
                    "reason": comparisons[0]["learning_points"][0],
                    "evidence": comparisons[0]["evidence"],
                }
            )
        limits = [
            "分析基于已采集作品和可见互动，覆盖范围不代表完整历史。",
            "同行排序衡量主题相似与可学习线索；互动总量不作为质量或流量因果结论。",
            "同行仅纳入有近30天发布时间证据的账号；样本不足不能判断其他账号已停止发稿。",
            "当前使用可解释的文本规则；未采集到的视频声音、画面和字幕不参与分析。",
        ]
        if not owner:
            limits.insert(0, "尚未连接自己的主页。")
        if any(not post.get("published_at") for post in own):
            limits.append(
                "部分稿件发布时间未知；最新稿件仅从时间已知的作品中选取，可能并非账号实际最新。"
            )
        return {
            "profile": portrait,
            "peers": comparisons,
            "peer_candidates": [peer for peer in candidates if peer["activity"] != "active"],
            "latest_post": latest,
            "audience": audience(latest, interactions, own),
            "guidance": guidance,
            "limitations": limits,
        }

    def state(self) -> dict[str, Any]:
        # Keep the outer account, core positioning and report in one read snapshot.
        if self.db.conn.in_transaction:
            return self._state()
        with self.db.conn:
            self.db.conn.execute("BEGIN")
            return self._state()

    def _state(self) -> dict[str, Any]:
        owner, own, peers, interactions = self._data()
        core_positioning = build_core_positioning(self)
        tasks = []
        for row in self.db.conn.execute(
            "SELECT t.id,t.type,t.status,t.payload_json,t.result_json FROM creator_collection c "
            "JOIN xhs_tasks t ON t.id=c.task_id "
            "WHERE json_extract(t.payload_json, '$.creator_owner_id')=? "
            "ORDER BY c.queued_at DESC LIMIT 30",
            ((owner or {}).get("creator_id", ""),),
        ).fetchall():
            result = json.loads(row["result_json"]) if row["result_json"] else {}
            search = row["type"] == "search"
            tasks.append(
                {
                    "id": row["id"],
                    "type": row["type"],
                    "status": row["status"],
                    "error": str(result.get("error", ""))[:2000],
                    "keyword": json.loads(row["payload_json"]).get("keyword") if search else None,
                    "result_count": len(result.get("notes", []))
                    if search and row["status"] == "completed" and result else None,
                }
            )
        return {
            "owner": owner,
            "core_positioning": core_positioning,
            "discovery_plan": core_positioning["discovery"],
            "posts": own,
            "report": self.report(),
            "coverage": {
                "own_posts": len(own),
                "peer_posts": sum(len(p) for p in peers.values()),
                "peers": len(peers),
                "posts_with_body": sum(bool(p.get("body")) for p in own),
                "interactions": len(interactions),
                "unknown_publication_time": sum(not p.get("published_at") for p in own),
            },
            "tasks": tasks,
        }

    def draft(self, title: str, body: str) -> dict[str, Any]:
        request = Draft(title=title, body=body)
        if not request.title and not request.body:
            raise ValueError("请先输入标题或正文")
        owner, own, peers, _ = self._data()
        advice = draft_advice(
            request.title, request.body, profile(own), own, (owner or {}).get("goal", "")
        )
        draft_profile = profile([{"note_id": "draft", "title": title, "body": body}])
        comparable = compare_peers(
            draft_profile, peers, {p["creator_id"]: p for p in self._rows("creator_profiles")}
        )
        comparable = [peer for peer in comparable if peer["activity"] == "active"]
        advice["peer_references"] = comparable[:3]
        for peer in comparable[:2]:
            advice["suggestions"].append(
                {
                    "title": f"参考有共同线索的博主 {peer['display_name']}",
                    "reason": " ".join(peer["learning_points"]),
                    "evidence": peer["evidence"],
                }
            )
        return advice

    def verify_peer_activity(self) -> dict[str, Any]:
        """Probe one public note for at most three related undated candidates.

        Probes share the research detail queue and its daily limit. Completed or
        failed probes are never retried automatically, even after a list refresh.
        """
        queued: list[str] = []
        pending: list[str] = []
        insufficient = 0
        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")
            owner, own, peers, _ = self._data()
            if not owner:
                return {"queued": 0, "pending": 0, "insufficient": 0,
                        "task_ids": [], "status": "needs_owner"}
            core = build_core_positioning(self)
            if core["status"] != "ready":
                return {"queued": 0, "pending": 0, "insufficient": 0, "task_ids": [],
                        "status": "waiting_positioning", "message": core["discovery"]["message"]}
            candidates = compare_peers(
                profile(own), peers,
                {item["creator_id"]: item for item in self._rows("creator_profiles")},
            )
            excluded = set(core["excluded_peer_ids"])
            unknown = [peer for peer in candidates if peer["activity"] == "unknown"
                       and peer["creator_id"] not in excluded][:3]
            now = activity.current_time()
            spent = self.db.conn.execute(
                "SELECT COUNT(*) FROM xhs_tasks WHERE type='detail' AND created_at>=? "
                "AND json_extract(payload_json,'$.creator_owner_id')=? "
                "AND json_extract(payload_json,'$.purpose')='peer_activity'",
                (datetime.now(UTC).date().isoformat(), owner["creator_id"]),
            ).fetchone()[0]
            for peer in unknown:
                creator_id = peer["creator_id"]
                previous_probe = self.db.conn.execute(
                    "SELECT id,status FROM xhs_tasks WHERE type='detail' "
                    "AND json_extract(payload_json,'$.creator_owner_id')=? "
                    "AND json_extract(payload_json,'$.creator_id')=? "
                    "AND json_extract(payload_json,'$.purpose')='peer_activity' "
                    "ORDER BY rowid LIMIT 1", (owner["creator_id"], creator_id),
                ).fetchone()
                if previous_probe:
                    if previous_probe["status"] in {"pending", "in_progress"}:
                        pending.append(previous_probe["id"])
                    else:
                        insufficient += 1
                    continue
                # Keep observed list order. An unknown date is not a claim that
                # this is the creator's newest work; one probe is a bounded check.
                unresolved = [
                    post for post in peers[creator_id]
                    if ((published := publication_time(post)) is None or published > now)
                    and post.get("url") and not post.get("detail_read")
                ]
                if not unresolved:
                    insufficient += 1
                    continue
                post = unresolved[0]
                existing = self.db.conn.execute(
                    "SELECT id,status FROM xhs_tasks WHERE type='detail' "
                    "AND json_extract(payload_json,'$.creator_owner_id')=? "
                    "AND json_extract(payload_json,'$.note_id')=? ORDER BY rowid DESC LIMIT 1",
                    (owner["creator_id"], post["note_id"]),
                ).fetchone()
                if existing:
                    if existing["status"] in {"pending", "in_progress"}:
                        pending.append(existing["id"])
                    else:
                        insufficient += 1
                    continue
                if spent >= 3:
                    insufficient += 1
                    continue
                payload = {
                    "note_id": post["note_id"], "creator_id": creator_id,
                    "note_url": post["url"], "creator_owner_id": owner["creator_id"],
                    "creator_studio": True, "purpose": "peer_activity",
                }
                task_id = self.queue.enqueue_with_id("detail", payload, daily_budget=14)
                if not task_id:
                    insufficient += 1
                    continue
                queued.append(task_id)
                spent += 1
                key = hashlib.sha256(
                    _json(["detail", owner["creator_id"], post["note_id"]]).encode()
                ).hexdigest()
                self.db.conn.execute(
                    "INSERT OR REPLACE INTO creator_collection VALUES(?,?,?)",
                    (key, task_id, datetime.now(UTC).isoformat()),
                )
        return {
            "queued": len(queued), "pending": len(queued) + len(pending),
            "insufficient": insufficient,
            "task_ids": queued + pending,
            "status": "queued" if queued else ("pending" if pending else "insufficient"),
        }

    def discover(self, *, manual: bool = False) -> dict[str, Any]:
        """Atomically plan work, allowing explicit requests to repeat finished searches."""
        # Database connections are per-thread. A SQLite write reservation protects
        # budget checks across tabs, threads and separate service instances.
        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")
            return self._discover(manual=manual)

    def _discover(self, *, manual: bool) -> dict[str, Any]:
        owner, own, peers, _ = self._data()
        if not owner:
            return {
                "queued": 0,
                "task_ids": [],
                "status": "needs_owner",
                "keywords": [],
                "message": "先连接自己的小红书主页。",
            }
        core = build_core_positioning(self)
        plan = core["discovery"]
        keywords = (
            [query["keyword"] for query in plan["queries"]] if core["status"] == "ready" else []
        )
        jobs: list[tuple[str, dict[str, Any]]] = [
            (
                "creator",
                {
                    "creator_id": owner["creator_id"],
                    "creator_url": owner.get("profile_url")
                    or f"https://www.xiaohongshu.com/user/profile/{owner['creator_id']}",
                    "creator_self": True,
                },
            )
        ]
        jobs.extend(("search", {"keyword": keyword}) for keyword in keywords)
        excluded = set(core["excluded_peer_ids"])
        comparisons = [peer for peer in compare_peers(
            profile(own), peers, {p["creator_id"]: p for p in self._rows("creator_profiles")}
        ) if peer["creator_id"] not in excluded] if core["status"] == "ready" else []
        jobs.extend(
            ("creator", {"creator_id": peer["creator_id"], "creator_url": peer["profile_url"]})
            for peer in comparisons[:3]
        )
        task_ids = []
        search_task_ids = []
        search_pending = 0
        today = datetime.now(UTC).date().isoformat()
        spent = {"own": 0, "peer": 0}
        for row in self.db.conn.execute(
            "SELECT t.payload_json,t.status FROM creator_collection c "
            "JOIN xhs_tasks t ON t.id=c.task_id WHERE c.queued_at>=? AND t.type='creator' "
            "AND json_extract(t.payload_json, '$.creator_owner_id')=?",
            (today, owner["creator_id"]),
        ).fetchall():
            existing = json.loads(row["payload_json"])
            if existing.get("creator_studio") and not (manual and row["status"] == "failed"):
                category = "own" if existing.get("creator_self") else "peer"
                spent[category] += 1
        budget_exhausted = False
        for task_type, payload in jobs:
            is_search = task_type == "search"
            category = "own" if payload.get("creator_self") else "peer"
            payload["creator_studio"] = True
            payload["creator_owner_id"] = owner["creator_id"]
            key = hashlib.sha256(_json([task_type, payload]).encode()).hexdigest()
            old = self.db.conn.execute(
                "SELECT c.queued_at,t.status FROM creator_collection c "
                "LEFT JOIN xhs_tasks t ON t.id=c.task_id WHERE c.job_key=?",
                (key,),
            ).fetchone()
            if old:
                if old["status"] in {"pending", "in_progress"}:
                    search_pending += int(is_search)
                    continue
                repeat = manual and (is_search or old["status"] == "failed")
                if old["queued_at"][:10] == today and not repeat:
                    continue
            if not is_search and spent[category] >= (1 if category == "own" else 3):
                budget_exhausted = True
                continue
            task_id = self.queue.enqueue_with_id(
                task_type, payload, daily_budget=None if is_search else 20,
            )
            if task_id:
                if is_search:
                    search_task_ids.append(task_id)
                else:
                    spent[category] += 1
                task_ids.append(task_id)
                self.db.conn.execute(
                    "INSERT OR REPLACE INTO creator_collection VALUES(?,?,?)",
                    (key, task_id, datetime.now(UTC).isoformat()),
                )
            else:
                budget_exhausted = True
        current_statuses = [
            row[0]
            for row in self.db.conn.execute(
                "SELECT t.status FROM creator_collection c JOIN xhs_tasks t ON t.id=c.task_id "
                "WHERE json_extract(t.payload_json, '$.creator_owner_id')=?",
                (owner["creator_id"],),
            ).fetchall()
        ]
        if task_ids:
            status = "queued"
        elif search_pending:
            status = "pending"
        elif budget_exhausted:
            status = "budget_exhausted"
        elif "failed" in current_statuses:
            status = "needs_retry"
        elif any(value in {"pending", "in_progress"} for value in current_statuses):
            status = "pending"
        else:
            status = "up_to_date"
        if core["status"] != "ready":
            message = plan["message"]
        elif search_task_ids:
            message = f"已安排 {len(search_task_ids)} 项同行搜索，浏览器扩展将依次采集。"
        elif search_pending:
            message = f"有 {search_pending} 项同行搜索已排队或正在采集。"
        elif budget_exhausted:
            message = "部分主页采集暂未安排。已有搜索结果可在候选区查看。"
        else:
            message = "采集任务按现有间隔执行。请保持扩展在线并已登录小红书。"
        return {
            "queued": len(task_ids),
            "task_ids": task_ids,
            "search_task_ids": search_task_ids,
            "status": status if core["status"] == "ready" or status in {
                "needs_retry", "budget_exhausted",
            } else "waiting_positioning",
            "keywords": keywords,
            "budget_exhausted": budget_exhausted,
            "discovery_plan": plan,
            "message": message,
        }
