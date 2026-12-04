"""Daily evidence, honest post-age comparisons and actionable local analysis."""

from __future__ import annotations

import json
import re
import threading
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from rednote_creator.performance_comparison import build_comparison
from rednote_creator.performance_conversion import build_conversion
from rednote_creator.performance_models import SettingsInput, SnapshotBatch, SyncResult
from rednote_creator.performance_periods import build_period_analysis

if TYPE_CHECKING:
    from rednote_creator.service import CreatorService

LOCAL = ZoneInfo("Asia/Shanghai")
MILESTONES = (1, 3, 7)
MILESTONE_BASIS = (
    "D1/D3/D7 为发布满24/72/168小时后24小时内的首个已知指标截止时间；并非精确24/72/168小时值。"
)


def current_time() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def topic_for(title: str) -> str:
    if re.search(r"如何|方法|评测|论文|提示词|token|skill|实践|终身互动", title, re.I):
        return "技术方法与实践"
    if re.search(r"算法|工程师|程序员|职场|上班|周[一二三四五]|复工", title):
        return "工作日记与职业感受"
    return "生活随笔与其他（待确认）"


def summarize_metrics(posts: list[dict[str, Any]], key: str = "metrics") -> dict[str, Any]:
    values: dict[str, list[float]] = defaultdict(list)
    for post in posts:
        for metric, record in post.get(key, {}).items():
            values[metric].append(record["value"])
    return {
        metric: {"median": median(items), "count": len(items)}
        for metric, items in sorted(values.items())
    }


def summarize_topics(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for post in posts:
        if post["visibility"] != "private":
            groups[post["topic"], post["content_type"]].append(post)
    topics = []
    for (topic, kind), members in groups.items():
        top = max(members, key=lambda p: p["metrics"].get("collects", {}).get("value", 0))
        total = sum(p["metrics"].get("collects", {}).get("value", 0) for p in members)
        milestones = {}
        for day in MILESTONES:
            cohort = [
                p["milestones"][str(day)]
                for p in members
                if p["milestones"][str(day)]["metrics"]
            ]
            milestones[str(day)] = {
                "post_count": len(cohort),
                "metrics": summarize_metrics(cohort),
            }
        topics.append(
            {
                "topic": topic,
                "content_type": kind,
                "post_count": len(members),
                "metrics": summarize_metrics(members),
                "milestones": milestones,
                "top_post_share": {
                    "metric": "collects",
                    "share": top["metrics"]["collects"]["value"] / total,
                    "note_id": top["note_id"],
                }
                if total
                else None,
                "classification": "标题规则初分，可手动修正；图文与视频分开",
                "note_ids": [p["note_id"] for p in members],
            }
        )
    return topics


class PerformanceService:
    def __init__(self, service: CreatorService):
        self.service = service
        self.db = service.db
        self.lock = threading.RLock()
        self.db.conn.executescript("""
          CREATE TABLE IF NOT EXISTS performance_snapshots (
            owner_id TEXT NOT NULL, note_id TEXT NOT NULL, observed_at TEXT NOT NULL,
            observed_day TEXT NOT NULL, payload_json TEXT NOT NULL,
            PRIMARY KEY(owner_id,note_id,observed_at));
          CREATE INDEX IF NOT EXISTS performance_snapshots_day
            ON performance_snapshots(owner_id,observed_day);
          CREATE TABLE IF NOT EXISTS performance_settings (
            owner_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS performance_topics (
            owner_id TEXT NOT NULL, note_id TEXT NOT NULL, topic TEXT NOT NULL,
            PRIMARY KEY(owner_id,note_id));
          CREATE TABLE IF NOT EXISTS performance_accounts (
            owner_id TEXT NOT NULL, observed_at TEXT NOT NULL, payload_json TEXT NOT NULL,
            PRIMARY KEY(owner_id,observed_at));
          CREATE TABLE IF NOT EXISTS performance_receipts (
            owner_id TEXT NOT NULL, observed_at TEXT NOT NULL, observed_day TEXT NOT NULL,
            accepted INTEGER NOT NULL, complete INTEGER NOT NULL,
            PRIMARY KEY(owner_id,observed_at));
        """)
        self.db.conn.commit()

    def _owner(self, owner_id: str | None = None) -> dict[str, Any]:
        owner = self.service.owner()
        if not owner:
            raise ValueError("请先设置自己的账号")
        if owner_id is not None and owner_id != owner["creator_id"]:
            raise ValueError("账号已经切换，请刷新后重试")
        return owner

    def _config(self, owner_id: str) -> dict[str, Any]:
        row = self.db.conn.execute(
            "SELECT payload_json FROM performance_settings WHERE owner_id=?", (owner_id,)
        ).fetchone()
        return {
            "enabled": True,
            "dashboard_display_name": "",
            "dashboard_account_number": "",
            "status": "never",
            "attempt_day": "",
            "attempts": 0,
            "last_attempt_at": None,
            "last_success_at": None,
            "next_attempt_at": None,
            "error": "",
            "last_coverage": None,
            **(json.loads(row[0]) if row else {}),
        }

    def _save_config(self, owner_id: str, config: dict[str, Any]) -> None:
        self.db.conn.execute(
            "INSERT OR REPLACE INTO performance_settings VALUES(?,?)", (owner_id, dump(config))
        )

    def sync_status(self) -> dict[str, Any]:
        owner = self.service.owner()
        if not owner:
            return {
                "owner_id": None,
                "enabled": False,
                "due": False,
                "status": "needs_owner",
                "binding_confirmed": False,
            }
        owner_id = owner["creator_id"]
        cfg = self._config(owner_id)
        now = current_time()
        today = now.astimezone(LOCAL).date().isoformat()
        attempts = cfg["attempts"] if cfg["attempt_day"] == today else 0
        success = parse(cfg["last_success_at"])
        next_at = parse(cfg["next_attempt_at"])
        bound = bool(cfg["dashboard_display_name"] and cfg["dashboard_account_number"])
        due = bool(
            cfg["enabled"]
            and bound
            and attempts < 3
            and (success is None or success.astimezone(LOCAL).date().isoformat() != today)
            and (next_at is None or now >= next_at)
        )
        status = "needs_binding" if not bound else cfg["status"]
        if not cfg["enabled"]:
            status = "disabled"
        return {
            **cfg,
            "owner_id": owner_id,
            "display_name": owner.get("display_name", ""),
            "timezone": "Asia/Shanghai",
            "binding_confirmed": bound,
            "due": due,
            "status": status,
            "attempts_today": attempts,
            "requirements": "Chrome与本地服务运行、后台保持登录；停机期间不补造历史数据",
        }

    def settings(self, payload: SettingsInput) -> dict[str, Any]:
        with self.lock, self.db.conn:
            owner_id = self._owner(payload.owner_id)["creator_id"]
            cfg = self._config(owner_id)
            if payload.enabled is not None:
                cfg["enabled"] = payload.enabled
            if payload.dashboard_display_name is not None:
                cfg["dashboard_display_name"] = payload.dashboard_display_name
            if payload.dashboard_account_number is not None:
                cfg["dashboard_account_number"] = payload.dashboard_account_number
            self._save_config(owner_id, cfg)
        return self.sync_status()

    def request_sync(self, owner_id: str | None = None) -> dict[str, Any]:
        with self.lock, self.db.conn:
            identity = self._owner(owner_id)["creator_id"]
            cfg = self._config(identity)
            if (
                not cfg["enabled"]
                or not cfg["dashboard_display_name"]
                or not cfg["dashboard_account_number"]
            ):
                raise ValueError("请先启用每日采集并确认后台账号名称")
            now = current_time()
            today = now.astimezone(LOCAL).date().isoformat()
            if cfg["attempt_day"] == today and cfg["attempts"] >= 3:
                raise ValueError("今日已尝试3次，请明日再试或手动浏览后台保存可见数据")
            next_at = parse(cfg["next_attempt_at"])
            if cfg["status"] == "rate_limited" and next_at is not None and next_at > now:
                raise ValueError("平台访问限制冷却中，请等待明日")
            cfg.update(last_success_at=None, next_attempt_at=None, status="requested", error="")
            self._save_config(identity, cfg)
        return self.sync_status()

    def sync_result(self, result: SyncResult) -> dict[str, Any]:
        with self.lock, self.db.conn:
            identity = self._owner(result.owner_id)["creator_id"]
            cfg = self._config(identity)
            now = current_time()
            today = now.astimezone(LOCAL).date().isoformat()
            count = (cfg["attempts"] if cfg["attempt_day"] == today else 0) + 1
            status = result.status
            error = result.error
            if status == "ok":
                receipt = self.db.conn.execute(
                    "SELECT observed_at,accepted,complete FROM performance_receipts "
                    "WHERE owner_id=? "
                    "AND observed_day=? ORDER BY observed_at DESC LIMIT 1",
                    (identity, today),
                ).fetchone()
                if not receipt or not receipt["accepted"]:
                    raise ValueError("当日尚无有效稿件快照，不能标记采集成功")
                if not receipt["complete"]:
                    status = "partial"  # type: ignore[assignment]
                    error = "只保存了部分作品，缺失分页或身份未能匹配；待补采"
                    detail = cfg.get("last_coverage")
                    if detail and detail["observed_at"] == receipt["observed_at"]:
                        reasons = [*detail["errors"], *(r["reason"] for r in detail["rejected"])]
                        counts = (
                            f"采集{detail['collected_posts']}篇，"
                            f"接受{detail['accepted']}篇，拒绝{detail['rejected_count']}篇"
                        )
                        error = (error + "；" + counts + "；" + "；".join(reasons[:5]))[:1000]
                else:
                    cfg["last_success_at"] = iso(now)
            tomorrow = (now.astimezone(LOCAL) + timedelta(days=1)).replace(
                hour=10, minute=0, second=0, microsecond=0
            )
            next_at = (
                tomorrow
                if status in {"ok", "rate_limited"} or count >= 3
                else (now + timedelta(hours=1))
            )
            cfg.update(
                status=status,
                error=error,
                attempt_day=today,
                attempts=count,
                last_attempt_at=iso(now),
                next_attempt_at=iso(next_at),
            )
            self._save_config(identity, cfg)
        return self.sync_status()

    def _resolve(
        self, owner_id: str, post: dict[str, Any]
    ) -> tuple[str, str | None, dict[str, Any]]:
        candidates = [
            json.loads(row[0])
            for row in self.db.conn.execute(
                "SELECT data_json FROM creator_posts WHERE creator_id=?", (owner_id,)
            )
        ]
        note_id = post.get("note_id")
        if note_id:
            known = self.db.conn.execute(
                "SELECT creator_id FROM creator_posts WHERE note_id=?", (note_id,)
            ).fetchone()
            if known and known[0] != owner_id:
                raise ValueError("作品不属于当前账号")
            matched = [p for p in candidates if p["note_id"] == note_id]
        else:
            published = parse(post["published_at"])
            if not published:
                raise ValueError("缺少作品ID及真实发布时间，不能确认作品")
            matched = []
            for candidate in candidates:
                other = parse(candidate.get("published_at"))
                if candidate.get("title") != post["title"] or other is None:
                    continue
                # Visible dashboard rows expose minutes, while stored details may expose seconds.
                same = other == published or (
                    published.second == 0 and other.replace(second=0, microsecond=0) == published
                )
                if same:
                    matched.append(candidate)
            if len(matched) != 1:
                raise ValueError("标题和发布时间未唯一匹配自己的作品，请打开作品详情补充ID")
            note_id = matched[0]["note_id"]
        previous = self.db.conn.execute(
            "SELECT payload_json FROM performance_snapshots WHERE owner_id=? AND note_id=? "
            "ORDER BY observed_at DESC LIMIT 1",
            (owner_id, note_id),
        ).fetchone()
        metadata = json.loads(previous[0]) if previous else {}
        if matched:
            metadata = {**matched[0], **metadata}
        old_time, new_time = parse(metadata.get("published_at")), parse(post["published_at"])
        same_minute = bool(
            old_time
            and new_time
            and old_time.replace(second=0, microsecond=0)
            == new_time.replace(second=0, microsecond=0)
        )
        canonical = (
            metadata.get("published_at")
            if new_time is None or same_minute
            else (post["published_at"])
        )
        return str(note_id), canonical, metadata

    def ingest(self, payload: SnapshotBatch) -> dict[str, Any]:
        with self.lock, self.db.conn:
            identity = self._owner(payload.owner_id)["creator_id"]
            cfg = self._config(identity)
            if payload.source == "creator_dashboard" and (
                payload.identity_basis != "confirmed_display_name"
                or not cfg["dashboard_display_name"]
                or payload.dashboard_display_name != cfg["dashboard_display_name"]
                or not cfg["dashboard_account_number"]
                or payload.dashboard_account_number != cfg["dashboard_account_number"]
            ):
                raise ValueError("后台账号名称未确认或与绑定账号不同，拒绝采集")
            if payload.observed_at > current_time() + timedelta(minutes=5):
                raise ValueError("采集时间不能在未来")
            observed_at = iso(payload.observed_at)
            observed_day = payload.observed_at.astimezone(LOCAL).date().isoformat()
            accepted = 0
            rejected: list[dict[str, Any]] = []
            identities: set[str] = set()
            for item in payload.posts:
                post = item.model_dump(mode="json")
                try:
                    note_id, published, metadata = self._resolve(identity, post)
                    for field in ("content_type", "visibility"):
                        if post[field] == "unknown" and metadata.get(field) not in (
                            None,
                            "unknown",
                        ):
                            post[field] = metadata[field]
                    if note_id in identities:
                        raise ValueError("同一批次出现重复作品")
                    identities.add(note_id)
                    post.update(
                        note_id=note_id,
                        published_at=published,
                        observed_at=observed_at,
                        source=payload.source,
                        source_url=payload.source_url,
                    )
                    old = self.db.conn.execute(
                        "SELECT payload_json FROM performance_snapshots WHERE owner_id=? "
                        "AND note_id=? AND observed_at=?",
                        (identity, note_id, observed_at),
                    ).fetchone()
                    if old and old[0] != dump(post):
                        raise ValueError("相同采集时间的数据冲突，请使用真实的新采集时间")
                    self.db.conn.execute(
                        "INSERT OR IGNORE INTO performance_snapshots VALUES(?,?,?,?,?)",
                        (identity, note_id, observed_at, observed_day, dump(post)),
                    )
                    accepted += 1
                except ValueError as exc:
                    rejected.append(
                        {"title": item.title, "note_id": item.note_id, "reason": str(exc)}
                    )
            if payload.account:
                account = payload.account.model_dump(mode="json")
                account["observed_at"] = observed_at
                self.db.conn.execute(
                    "INSERT OR IGNORE INTO performance_accounts VALUES(?,?,?)",
                    (identity, observed_at, dump(account)),
                )
            coverage = payload.coverage
            complete = bool(
                accepted
                and not rejected
                and (
                    coverage is None
                    or (
                        coverage.complete
                        and not coverage.errors
                        and coverage.collected_posts == len(payload.posts)
                        and (
                            coverage.expected_posts is None
                            or coverage.expected_posts == len(payload.posts)
                        )
                    )
                )
            )
            self.db.conn.execute(
                "INSERT OR REPLACE INTO performance_receipts VALUES(?,?,?,?,?)",
                (identity, observed_at, observed_day, accepted, int(complete)),
            )
            previous_coverage = cfg.get("last_coverage")
            if previous_coverage is None or observed_at >= previous_coverage["observed_at"]:
                errors = [error[:250] for error in coverage.errors[:5]] if coverage else []
                if coverage and coverage.collected_posts != len(payload.posts):
                    errors.append("分页报告的采集数与实际提交行数不一致")
                if (
                    coverage
                    and coverage.expected_posts is not None
                    and coverage.expected_posts != len(payload.posts)
                ):
                    errors.append(
                        f"后台显示{coverage.expected_posts}篇，实际提交{len(payload.posts)}篇"
                    )
                cfg["last_coverage"] = {
                    "observed_at": observed_at,
                    "source": payload.source,
                    "complete": complete,
                    "accepted": accepted,
                    "pages": coverage.pages if coverage else None,
                    "expected_posts": coverage.expected_posts if coverage else None,
                    "collected_posts": len(payload.posts),
                    "reported_collected_posts": coverage.collected_posts if coverage else None,
                    "errors": errors[:7],
                    "rejected_count": len(rejected),
                    "rejected": [
                        {
                            "note_id": r["note_id"],
                            "title": r["title"][:100],
                            "reason": r["reason"][:250],
                        }
                        for r in rejected[:5]
                    ],
                }
                self._save_config(identity, cfg)
        return {
            "ok": True,
            "accepted": accepted,
            "rejected": rejected,
            "complete": complete,
            "observed_at": observed_at,
        }

    def set_topic(self, note_id: str, topic: str, owner_id: str | None = None) -> dict[str, Any]:
        with self.lock, self.db.conn:
            identity = self._owner(owner_id)["creator_id"]
            found = self.db.conn.execute(
                "SELECT 1 FROM performance_snapshots WHERE owner_id=? AND note_id=?",
                (identity, note_id),
            )
            if not found.fetchone():
                raise ValueError("当前账号尚无此稿件的表现数据")
            self.db.conn.execute(
                "INSERT OR REPLACE INTO performance_topics VALUES(?,?,?)",
                (identity, note_id, topic),
            )
        return self.report()

    def _milestones(self, history: list[dict[str, Any]], published: str | None) -> dict[str, Any]:
        pub = parse(published)
        keys = sorted({k for p in history for k in p["metrics"]})
        result = {}
        for day in MILESTONES:
            selected: dict[str, Any] = {}
            if pub:
                for post in history:
                    for key, metric in post["metrics"].items():
                        cutoff = parse(metric.get("as_of"))
                        if cutoff is None:
                            continue
                        age = (cutoff - pub).total_seconds() / 3600
                        if day * 24 <= age < (day + 1) * 24 and (
                            key not in selected or age < selected[key]["age_hours"]
                        ):
                            selected[key] = {
                                **metric,
                                "observed_at": post["observed_at"],
                                "age_hours": round(age, 3),
                            }
            missing = [key for key in keys if key not in selected]
            pending = pub is not None and current_time() < pub + timedelta(days=day)
            status = (
                "pending"
                if pending
                else (
                    "available"
                    if selected and not missing
                    else "partial"
                    if selected
                    else "missing"
                )
            )
            result[str(day)] = {"status": status, "metrics": selected, "missing_metrics": missing}
        return result

    @staticmethod
    def _advice_direction(post: dict[str, Any]) -> str:
        topic = post.get("topic") or topic_for(post["title"])
        known = {
            "技术方法与实践": "technical",
            "技术方法": "technical",
            "论文解读": "technical",
            "工作日记与职业感受": "diary",
            "工作日记": "diary",
            "职业感受": "diary",
            "生活随笔与其他（待确认）": "life",
            "生活随笔": "life",
            "生活与情绪": "life",
        }
        # An unfamiliar manual label is intentional; do not override it from the title.
        return known.get(topic, "neutral")

    @staticmethod
    def _title_action(direction: str) -> str:
        return {
            "technical": "把真实问题或方法的适用场景放在标题前半句；正文说明步骤、证据和限制。",
            "diary": "把当天最重要的真实事件、选择或感受变化放在前半句；"
            "正文讲清发生了什么、你怎么想、后来怎样。",
            "life": "把一个具体场景或真实变化放在前半句；正文保留观察细节与自己的感受。",
            "neutral": "把这篇最具体的内容放在标题前半句；保持你确认的主题与表达方式，"
            "不要为制造看点补写未发生的经历。",
        }[direction]

    @staticmethod
    def _advice(post: dict[str, Any]) -> list[dict[str, Any]]:
        metrics = post["metrics"]
        values = {key: metric["value"] for key, metric in metrics.items()}
        evidence = [{"note_id": post["note_id"], "title": post["title"], "metrics": values}]
        result = []
        direction = PerformanceService._advice_direction(post)
        extensions = {
            "technical": (
                "围绕这篇补一篇可操作的实践稿",
                "选正文中一个方法，补充你真实遇到的问题、操作步骤、验证结果和适用限制；"
                "没有做过的实验请写成待验证计划。",
            ),
            "diary": (
                "延续这篇里的真实事件与个人选择",
                "从这篇记录的一件事继续写：后来发生了什么，你作了什么选择，感受是否改变；"
                "保留个人日记的口吻，没有后续就写当时尚未想清楚的地方。",
            ),
            "life": (
                "围绕一个生活场景补充后续观察",
                "选择这篇里的一个具体场景，写后来看到的细节、发生的变化或自己的新感受；"
                "没有真实后续就换一个确实经历过的场景，不必强行提炼教程。",
            ),
            "neutral": (
                "沿着你确认的主题延展一篇",
                "从这篇内容中选一个尚未展开的细节，沿用你确认的主题与表达方式补充；"
                "先说明这篇想让读者了解什么，再选择真实材料，不预设它是教程或日记。",
            ),
        }
        if values.get("collects", 0) >= 5:
            next_title, next_action = extensions[direction]
            result.append(
                {
                    "kind": "publish",
                    "title": next_title,
                    "reason": f"《{post['title']}》已观察到{values['collects']:g}次收藏。"
                    "收藏说明有人愿意保存，尚不能证明读完或实际采用。",
                    "action": next_action,
                    "evidence": evidence,
                }
            )
        if values.get("comments", 0) >= 3:
            result.append(
                {
                    "kind": "revise",
                    "title": "把读者的问题补进正文",
                    "reason": f"《{post['title']}》有{values['comments']:g}条评论，值得逐条阅读。",
                    "action": "先区分提问、共鸣和争议；将重复提问改成一个小节，"
                    "开头说明本文回应什么。"
                    "当前统计未读取评论内容，不预设读者具体诉求。",
                    "evidence": evidence,
                }
            )
        if re.match(r"^\d{8}", post["title"]):
            result.append(
                {
                    "kind": "revise",
                    "title": "给标题补一个具体看点",
                    "reason": "标题以日期开头，陌生读者尚不清楚这篇的具体内容。",
                    "action": "保留日期作系列标记。" + PerformanceService._title_action(direction),
                    "evidence": evidence,
                }
            )
        if not result:
            result.append(
                {
                    "kind": "collect",
                    "title": "先积累同龄样本，再修改一个变量",
                    "reason": "当前证据不足以判断内容方向优劣。",
                    "action": "记录D1、D3、D7的实际数据；下一篇保持主题与形式相近，"
                    "只改变标题看点或正文结构之一，再比较同龄指标。",
                    "evidence": evidence,
                }
            )
        validation_focus = {
            "technical": "收藏数及评论中是否出现具体的应用、复现提问",
            "diary": "评论中是否回应这段经历、个人选择或感受，并观察同类日记的观看表现",
            "life": "评论是否回应场景与感受、点赞和观看表现",
            "neutral": "与你本篇目的相符的读者反馈、收藏与观看表现",
        }[direction]
        for item in result:
            item["validation"] = (
                "发布后D7对比同主题同形式稿件的" + validation_focus + "；"
                "同时看官方封面点击率、观看规模与实际数据龄，不预设读者反馈内容。"
                "若截止时间未知，暂不做同龄结论。"
            )
        return result

    @staticmethod
    def _benchmark_advice(posts: list[dict[str, Any]]) -> None:
        for post in posts:
            if post["visibility"] == "private":
                continue
            metric = post["milestones"]["7"]["metrics"].get("cover_ctr")
            if metric is None:
                continue
            peers = [
                p
                for p in posts
                if p["note_id"] != post["note_id"]
                and p["topic"] == post["topic"]
                and p["content_type"] == post["content_type"]
                and p["visibility"] != "private"
                and "cover_ctr" in p["milestones"]["7"]["metrics"]
            ]
            if len(peers) < 3:
                continue
            baseline = median(p["milestones"]["7"]["metrics"]["cover_ctr"]["value"] for p in peers)
            if metric["value"] >= baseline:
                continue
            post["advice"].insert(
                0,
                {
                    "kind": "revise",
                    "title": "先验证标题和封面是否讲清看点",
                    "reason": f"《{post['title']}》D7官方封面点击率{metric['value']:.1%}，"
                    f"低于同主题同形式另{len(peers)}篇的中位数{baseline:.1%}。"
                    "这是观察差异，不能排除流量来源和封面曝光量的影响。",
                    "action": PerformanceService._title_action(
                        PerformanceService._advice_direction(post)
                    )
                    + "封面只突出一个看点；记录修改时间，下一篇先只验证这一处变化。",
                    "validation": "下一篇D7对照同组官方封面点击率，并检查封面曝光量与观看规模；"
                    "若曝光很少或数据龄相差较大，继续收集样本，不认定改动有效。",
                    "evidence": [
                        {
                            "note_id": p["note_id"],
                            "title": p["title"],
                            "metrics": {
                                "cover_ctr": p["milestones"]["7"]["metrics"]["cover_ctr"]["value"]
                            },
                            "as_of": p["milestones"]["7"]["metrics"]["cover_ctr"]["as_of"],
                        }
                        for p in [post, *peers[:3]]
                    ],
                    "benchmark": {
                        "day": 7,
                        "metric": "cover_ctr",
                        "median": baseline,
                        "other_post_count": len(peers),
                    },
                },
            )

    def _publication_counts(self, owner_id: str, posts: list[dict[str, Any]]) -> dict[str, Any]:
        # Dashboard rows already carry the owner's topic corrections and latest title.
        topics = {post["note_id"]: post["topic"] for post in posts}
        for note_id, title in self.db.conn.execute(
            "SELECT note_id, json_extract(data_json, '$.title') FROM creator_posts "
            "WHERE creator_id=?", (owner_id,),
        ):
            if note_id not in topics:
                topics[note_id] = topic_for(title) if title else "待分类"
        counts = Counter(topics.values())
        return {
            "total": len(topics),
            "topics": [{"topic": topic, "count": count} for topic, count in
                       sorted(counts.items(), key=lambda item: (-item[1], item[0]))],
        }

    def report(self, period_start: date | None = None,
               period_end: date | None = None) -> dict[str, Any]:
        owner = self.service.owner()
        if not owner:
            return {
                "owner_id": None,
                "sync": self.sync_status(),
                "posts": [],
                "topics": [],
                "account": {},
                "advice": [],
                "limitations": [],
                "milestone_basis": MILESTONE_BASIS,
                "conversion": build_conversion([], {}, current_time()),
                "comparison": build_comparison([], {}),
                "period_analysis": build_period_analysis([], {}, [], period_start, period_end),
            }
        identity = owner["creator_id"]
        histories: dict[str, list[dict[str, Any]]] = defaultdict(list)
        days: set[str] = set()
        for row in self.db.conn.execute(
            "SELECT * FROM performance_snapshots WHERE owner_id=? ORDER BY observed_at", (identity,)
        ):
            histories[row["note_id"]].append(json.loads(row["payload_json"]))
            days.add(row["observed_day"])
        overrides = dict(
            self.db.conn.execute(
                "SELECT note_id,topic FROM performance_topics WHERE owner_id=?", (identity,)
            )
        )
        posts = []
        for note_id, history in histories.items():
            post = dict(history[-1])
            post.update(
                topic=overrides.get(note_id) or topic_for(post["title"]),
                topic_source="manual" if note_id in overrides else "rule",
                milestones=self._milestones(history, post["published_at"]),
                snapshot_count=len(history),
            )
            daily_history = {
                datetime.fromisoformat(p["observed_at"]).astimezone(LOCAL).date().isoformat(): p
                for p in history
            }
            post["history"] = [
                {"observed_at": p["observed_at"], "metrics": p["metrics"]}
                for p in list(daily_history.values())[-30:]
            ]
            post["advice"] = self._advice(post)
            posts.append(post)
        posts.sort(
            key=lambda p: parse(p["published_at"]) or datetime.min.replace(tzinfo=UTC),
            reverse=True,
        )
        topics = summarize_topics(posts)
        totals: dict[str, Any] = {}
        # Cumulative post event counts are not account-period totals or distinct viewers.
        for key in ("views", "impressions", "likes", "comments", "collects", "shares"):
            known = [
                p["metrics"][key]
                for p in posts
                if key in p["metrics"] and p["visibility"] != "private"
            ]
            if known:
                cutoffs = {m["as_of"] for m in known}
                totals[key] = {
                    "value": sum(m["value"] for m in known),
                    "count": len(known),
                    "as_of": next(iter(cutoffs)) if len(cutoffs) == 1 else None,
                    "basis": "已采集稿件各自最新累计次数之和，非账号期间人数或去重人数",
                    "mixed_cutoffs": len(cutoffs) != 1 or None in cutoffs,
                }
        account_history = [
            json.loads(row[0])
            for row in self.db.conn.execute(
                "SELECT payload_json FROM performance_accounts WHERE owner_id=? "
                "ORDER BY observed_at",
                (identity,),
            )
        ]
        account = {
            "observed_post_count": len(posts),
            "snapshot_days": len(days),
            "latest_observed_at": max((p["observed_at"] for p in posts), default=None),
            "post_totals": totals,
            "official_metrics": account_history[-1] if account_history else None,
            "official_history": account_history,
            "overall_avg_watch_seconds": None,
            "private_posts_excluded": sum(p["visibility"] == "private" for p in posts),
        }
        conversion = build_conversion(posts, histories, current_time())
        period_analysis = build_period_analysis(
            posts, histories, account_history, period_start, period_end)
        selected_ids = set(period_analysis["publications"]["note_ids"])
        selected_posts = [p for p in posts if p["note_id"] in selected_ids]
        period_analysis["topics"] = summarize_topics(selected_posts)
        period_analysis["conversion"] = build_conversion(
            selected_posts, histories, current_time())
        self._benchmark_advice(posts)
        recent = [p for p in posts if p["visibility"] != "private" and p["published_at"]][:2]
        recent_ids = {p["note_id"] for p in recent}
        for post in posts:
            post["advice"] = post["advice"][:3] if post["note_id"] in recent_ids else []
        advice = [a for p in recent for a in p["advice"]]
        limitations = [
            "累计表现受发稿时间、置顶和流量来源影响；不能视为同龄的公平排名。",
            "日更指标未显示截止时间时保留未知，不参与D1/D3/D7比较。",
            "时长中位数描述一篇典型作品，不是账号观众人均时长。",
            "不使用实时观看数除以昨日曝光冒充封面点击率；不合计稿件涨粉冒充账号净增。",
            "建议由本地统计规则生成，引用实际数据；不推断个体停留或人口属性。",
        ]
        return {
            "owner_id": identity,
            "publication_counts": self._publication_counts(identity, posts),
            "sync": self.sync_status(),
            "posts": posts,
            "topics": topics,
            "account": account,
            "advice": advice,
            "limitations": limitations,
            "milestone_basis": MILESTONE_BASIS,
            "conversion": conversion,
            "comparison": build_comparison(posts, histories),
            "period_analysis": period_analysis,
        }
