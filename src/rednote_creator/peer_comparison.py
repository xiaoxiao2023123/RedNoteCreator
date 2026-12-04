"""Compare confirmed peers using public samples and actual local observations only."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from statistics import median
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from rednote_creator.activity import current_time, publication_time

if TYPE_CHECKING:
    from rednote_creator.service import CreatorService

METRICS = {"likes": "like_count", "collects": "collect_count", "comments": "comment_count"}
HISTORY_DAYS = 90
MAX_HISTORY = 20_000
MAX_SAMPLE = 300
DEFAULT_RECENT_COUNT = 5


def initialize(service: CreatorService) -> None:
    service.db.conn.executescript("""
        CREATE TABLE IF NOT EXISTS creator_public_snapshots (
            owner_id TEXT NOT NULL, creator_id TEXT NOT NULL, note_id TEXT NOT NULL,
            observed_at TEXT NOT NULL, metrics_json TEXT NOT NULL,
            PRIMARY KEY(owner_id, creator_id, note_id, observed_at));
        CREATE INDEX IF NOT EXISTS public_snapshot_time
            ON creator_public_snapshots(owner_id, observed_at);
    """)


def record_observation(service: CreatorService, owner_id: str, post: dict[str, Any],
                       observed_at: str) -> None:
    """Called inside ingest's transaction, before sparse values can be carried forward."""
    metrics = {name: post[field] for name, field in METRICS.items()
               if post.get(field) is not None}
    if not owner_id or not metrics:
        return
    service.db.conn.execute(
        "INSERT INTO creator_public_snapshots VALUES(?,?,?,?,?) "
        "ON CONFLICT(owner_id,creator_id,note_id,observed_at) DO UPDATE SET "
        "metrics_json=json_patch(metrics_json,excluded.metrics_json)",
        (owner_id, post["creator_id"], post["note_id"], observed_at, json.dumps(metrics)),
    )


def trim_history(service: CreatorService, owner_id: str, observed_at: str) -> None:
    cutoff = (datetime.fromisoformat(observed_at) - timedelta(days=HISTORY_DAYS)).isoformat()
    service.db.conn.execute(
        "DELETE FROM creator_public_snapshots WHERE owner_id=? AND observed_at<?",
        (owner_id, cutoff),
    )
    service.db.conn.execute(
        "DELETE FROM creator_public_snapshots WHERE rowid IN (SELECT rowid "
        "FROM creator_public_snapshots WHERE owner_id=? ORDER BY observed_at DESC,rowid DESC "
        "LIMIT -1 OFFSET ?)", (owner_id, MAX_HISTORY),
    )


def _latest_relations(service: CreatorService, owner_id: str) -> list[dict[str, Any]]:
    from rednote_creator.research import PROMPT_VERSION

    if not service.db.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_jobs'"
    ).fetchone():
        return []
    row = service.db.conn.execute(
        "SELECT data_json FROM research_jobs WHERE owner_id=? AND status='complete' "
        "AND json_extract(data_json,'$.report.prompt_version')=? ORDER BY rowid DESC LIMIT 1",
        (owner_id, PROMPT_VERSION),
    ).fetchone()
    return list(json.loads(row[0])["report"].get("peers", [])) if row else []


def _summary(posts: list[dict[str, Any]]) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    for name, field in METRICS.items():
        values = [post[field] for post in posts if post.get(field) is not None]
        metrics[name] = {"known_posts": len(values), "total": sum(values) if values else None,
                         "median": median(values) if values else None}
    return {"posts": len(posts), "metrics": metrics}


def _recent_key(own: list[dict[str, Any]], peer: list[dict[str, Any]]) -> str:
    def inputs(posts: list[dict[str, Any]]) -> list[list[Any]]:
        return [[p["note_id"], p["title"], p["published_at"], p["content_type"],
                 p.get("body") if p.get("detail_read") else None] for p in posts]

    return hashlib.sha256(json.dumps([inputs(own), inputs(peer)]).encode()).hexdigest()


def _private_own_notes(service: CreatorService, owner_id: str) -> set[str]:
    """Use the owner's latest known visibility; unknown is not evidence of privacy."""
    if not service.db.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='performance_snapshots'"
    ).fetchone():
        return set()
    private: set[str] = set()
    for row in service.db.conn.execute(
        "SELECT note_id,json_extract(payload_json,'$.visibility') AS visibility "
        "FROM performance_snapshots WHERE owner_id=? ORDER BY observed_at", (owner_id,),
    ):
        if row["visibility"] == "private":
            private.add(row["note_id"])
        elif row["visibility"] == "public":
            private.discard(row["note_id"])
    return private


def _change(service: CreatorService, owner_id: str, creator_id: str,
            posts: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown", "from_observed_at": None, "to_observed_at": None,
        "mixed_intervals": False, "intervals": [],
        "metrics": {name: {"posts": 0, "total_delta": None, "median_delta": None,
                           "mixed_intervals": False, "intervals": []}
                    for name in METRICS},
    }
    if not posts:
        return result
    titles = {post["note_id"]: str(post.get("title") or post["note_id"]) for post in posts}
    rows = service.db.conn.execute(
        "SELECT note_id,observed_at,metrics_json FROM creator_public_snapshots "
        "WHERE owner_id=? AND creator_id=? ORDER BY observed_at",
        (owner_id, creator_id),
    ).fetchall()
    histories: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["note_id"] in titles:
            histories[row["note_id"]].append({
                "observed_at": row["observed_at"], "metrics": json.loads(row["metrics_json"]),
            })
    all_intervals: dict[str, dict[str, str]] = {}
    for name in METRICS:
        values = []
        intervals = []
        for note_id, history in sorted(histories.items()):
            if len(history) < 2:
                continue
            first, last = history[0], history[-1]
            if name not in first["metrics"] or name not in last["metrics"]:
                continue
            values.append(last["metrics"][name] - first["metrics"][name])
            interval = {"note_id": note_id, "title": titles[note_id],
                        "from_observed_at": first["observed_at"],
                        "to_observed_at": last["observed_at"]}
            intervals.append(interval)
            all_intervals[note_id] = interval
        if values:
            result["status"] = "available"
            result["metrics"][name] = {
                "posts": len(values), "total_delta": sum(values), "median_delta": median(values),
                "intervals": intervals, "mixed_intervals": len({
                    (i["from_observed_at"], i["to_observed_at"]) for i in intervals}) > 1,
            }
    if all_intervals:
        result["intervals"] = list(all_intervals.values())
        result["from_observed_at"] = min(i["from_observed_at"] for i in all_intervals.values())
        result["to_observed_at"] = max(i["to_observed_at"] for i in all_intervals.values())
        result["mixed_intervals"] = len({
            (i["from_observed_at"], i["to_observed_at"]) for i in all_intervals.values()}) > 1
    return result


def build_peer_comparison(
    service: CreatorService, owner_id: str | None = None,
    period_start: date | None = None, period_end: date | None = None,
    *, shortlist: list[dict[str, Any]] | None = None, recent_count: int | None = None,
) -> dict[str, Any]:
    """No model invocation or qualification by shared topic; no popularity ranking."""
    now = current_time().astimezone(UTC)
    start = now - timedelta(days=30)
    end = now
    if (period_start is None) != (period_end is None) or (
        period_start and period_end and period_start > period_end
    ):
        raise ValueError("请选择完整且起止顺序正确的分析时段")
    if period_start and period_end:
        local = ZoneInfo("Asia/Shanghai")
        start = datetime.combine(period_start, time.min, local).astimezone(UTC)
        end = datetime.combine(period_end, time.max, local).astimezone(UTC)
    previous_start = start - (end - start + timedelta(microseconds=1))
    previous_end = start - timedelta(microseconds=1)
    result: dict[str, Any] = {
        "owner_id": None, "status": "needs_verification", "period": {
            "start": start.isoformat(), "end": end.isoformat(),
            "label": "所选时段发布样本" if period_start else "近30天发布样本"},
        "previous_period": {"start": previous_start.isoformat(), "end": previous_end.isoformat()},
        "scope_note": (
            "展示所选时段发布作品的公开赞藏评累计值与已见发稿数；"
            "不是该时段发生的互动、曝光、涨粉或完整账号。"),
        "confirmed": [], "writing_references": [], "pending": [], "pending_count": 0,
        "excluded": [],
        "limitations": [
            "同定位来自当前账号最新已完成的现行版本正文报告，仍是基于少量样本的判断。",
            "各项合计与中位数只计已知值，未知不当零；公开计数采集时刻可能不同。",
            "本人后台已确认的私密稿件不参与公开对比；可见范围未知不推断为私密。",
            "发稿数仅计已采集且日期已知的作品；前后时段覆盖可能不同，差值不代表完整账号的频率变化。",
            "公开指标观察时间为本机接收时间，不是平台指标截止时间；延迟回执可能滞后。",
            "变化只用每篇作品真实首末观察均已知的指标，逐项列篇数；不代表整个账号增长。",
            "逐篇观察区间可能不同，汇总起止只是区间外边界；混合区间合计不是共同期间增长。",
            "自己与同行的观察起止时间可能不同，不按不同跨度的增量横向排名。",
            "旧数据没有采集时间，只能作为现状基线；不足两次观察时变化未知。",
            f"历史最多保留{HISTORY_DAYS}天、每工作区{MAX_HISTORY}条；每账号最多{MAX_SAMPLE}篇近期样本。",
            "即使同体裁和发布区间一致，稿龄、粉丝规模及流量来源也可能不同，不据此排名。",
        ],
    }
    if recent_count is not None:
        result.update(period=None, previous_period=None, recent_count=recent_count, scope_note=(
            f"按各账号已采集作品的实际发布时间，各取最近 {recent_count} 篇公开稿件。"
            "赞藏评为已见累计值，正文覆盖逐篇标注。"))
        result["limitations"][3] = "发布时间未知的作品不参与排序。各账号发稿间隔与稿龄可能不同。"
    if owner_id is None:
        owner_id = (service.owner() or {}).get("creator_id", "")
    if not owner_id or not service.db.conn.execute(
        "SELECT 1 FROM creator_profiles WHERE creator_id=?", (owner_id,),
    ).fetchone():
        result["status"] = "no_owner"
        return result
    result["owner_id"] = owner_id
    own: list[dict[str, Any]] = []
    peers: dict[str, list[dict[str, Any]]] = defaultdict(list)
    private = _private_own_notes(service, owner_id)
    for post in service._rows("creator_posts"):
        if post["creator_id"] == owner_id:
            if post["note_id"] not in private:
                own.append(post)
        else:
            peers[post["creator_id"]].append(post)
    profiles = {p["creator_id"]: p for p in service._rows("creator_profiles")}
    if shortlist is None:
        relations = {item["creator_id"]: item for item in _latest_relations(service, owner_id)}
        ordered_peers = sorted(peers)
    else:
        relations = {item["creator_id"]: item | {
            "relation": "same_position", "selection_reason": item["reason"],
        } for item in shortlist[:2]}
        ordered_peers = list(relations)
        result["limitations"][0] = "比较名单沿用模型选出的相似账号，结果只覆盖已见公开作品。"

    def within(posts: list[dict[str, Any]], lower: datetime,
               upper: datetime) -> list[dict[str, Any]]:
        dated = [(publication_time(post), post) for post in posts]
        return [post for date, post in sorted(
            ((date, post) for date, post in dated if date is not None and lower <= date <= upper),
            key=lambda item: (item[0], item[1]["note_id"]), reverse=True,
        )][:MAX_SAMPLE]

    def recent(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return within(posts, datetime.min.replace(tzinfo=UTC), now)[:recent_count]

    own_previous = within(own, previous_start, previous_end) if recent_count is None else []
    own = within(own, start, end) if recent_count is None else recent(own)
    for creator_id in ordered_peers:
        posts = peers.get(creator_id, [])
        relation = relations.get(creator_id, {})
        item: dict[str, Any] = {
            "creator_id": creator_id, "display_name": profiles.get(creator_id, {}).get(
                "display_name", relation.get("display_name", creator_id)),
            "relation": relation.get("relation", "pending"),
            "reason": relation.get("selection_reason", "尚无正文报告确认同定位"),
        }
        category = {"same_position": "confirmed", "writing_reference": "writing_references",
                    "not_comparable": "excluded"}.get(item["relation"], "pending")
        if category == "confirmed":
            current = within(posts, start, end) if recent_count is None else recent(posts)
            previous = within(posts, previous_start, previous_end) if recent_count is None else []
            if shortlist is not None:
                item["rank"] = relation["rank"]
            if recent_count is not None:
                item["sample_posts"] = {"own": own, "peer": current}
                item["sample_key"] = _recent_key(own, current)
            item["account"] = {}
            for key, current_posts, previous_posts in (
                ("own", own, own_previous), ("peer", current, previous),
            ):
                summary = _summary(current_posts)
                dates = [value for p in current_posts if (value := publication_time(p)) is not None]
                if recent_count is None:
                    summary.update(previous_posts=len(previous_posts),
                                   observed_post_delta=len(current_posts) - len(previous_posts))
                summary.update(
                    first_published_at=min(dates).isoformat() if dates else None,
                    last_published_at=max(dates).isoformat() if dates else None,
                )
                item["account"][key] = summary
            item["strata"] = []
            for content_type in ("image", "video", "text"):
                a = [p for p in own if p.get("content_type") == content_type]
                b = [p for p in current if p.get("content_type") == content_type]
                if not a or not b:
                    continue
                item["strata"].append({
                    "content_type": content_type, "own": _summary(a), "peer": _summary(b),
                    "own_change": _change(service, owner_id, owner_id, a),
                    "peer_change": _change(service, owner_id, creator_id, b),
                })
            item["sample_status"] = "comparable" if item["strata"] else "insufficient"
            if recent_count is None:
                item["sample_note"] = (
                    "同发布区间的公开样本；下方按体裁细分。" if item["strata"]
                    else "缺少双方同体裁样本；账号层仅描述各自已见公开内容，不作公平排名。")
        result[category].append(item)
    if result["confirmed"]:
        result["status"] = "ready"
    result["pending_count"] = len(result["pending"])
    result["pending"] = result["pending"][:20]
    return result
