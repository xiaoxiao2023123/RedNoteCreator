"""Compare confirmed peers using public samples and actual local observations only."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING, Any

from rednote_creator.activity import current_time, publication_time

if TYPE_CHECKING:
    from rednote_creator.service import CreatorService

METRICS = {"likes": "like_count", "collects": "collect_count", "comments": "comment_count"}
HISTORY_DAYS = 90
MAX_HISTORY = 20_000
MAX_SAMPLE = 300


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


def build_peer_comparison(service: CreatorService, owner_id: str | None = None) -> dict[str, Any]:
    """No model invocation or qualification by shared topic; no popularity ranking."""
    now = current_time().astimezone(UTC)
    start = now - timedelta(days=30)
    result: dict[str, Any] = {
        "owner_id": None, "status": "needs_verification", "period": {
            "start": start.isoformat(), "end": now.isoformat(), "label": "近30天发布样本"},
        "scope_note": "仅比较同体裁、同发布区间的已采集公开赞藏评；不是曝光、涨粉或完整账号。",
        "confirmed": [], "writing_references": [], "pending": [], "pending_count": 0,
        "excluded": [],
        "limitations": [
            "同定位来自当前账号最新已完成的现行版本正文报告，仍是基于少量样本的判断。",
            "各项合计与中位数只计已知值，未知不当零；公开计数采集时刻可能不同。",
            "公开指标观察时间为本机接收时间，不是平台指标截止时间；延迟回执可能滞后。",
            "变化只用每篇作品真实首末观察均已知的指标，逐项列篇数；不代表整个账号增长。",
            "逐篇观察区间可能不同，汇总起止只是区间外边界；混合区间合计不是共同期间增长。",
            "自己与同行的观察起止时间可能不同，不按不同跨度的增量横向排名。",
            "旧数据没有采集时间，只能作为现状基线；不足两次观察时变化未知。",
            f"历史最多保留{HISTORY_DAYS}天、每工作区{MAX_HISTORY}条；每账号最多{MAX_SAMPLE}篇近期样本。",
            "即使同体裁和发布区间一致，稿龄、粉丝规模及流量来源也可能不同，不据此排名。",
        ],
    }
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
    for post in service._rows("creator_posts"):
        if post["creator_id"] == owner_id:
            own.append(post)
        else:
            peers[post["creator_id"]].append(post)
    profiles = {p["creator_id"]: p for p in service._rows("creator_profiles")}
    relations = {item["creator_id"]: item for item in _latest_relations(service, owner_id)}

    def recent(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        dated = [(publication_time(post), post) for post in posts]
        return [post for date, post in sorted(
            ((date, post) for date, post in dated if date is not None and start <= date <= now),
            key=lambda item: (item[0], item[1]["note_id"]), reverse=True,
        )][:MAX_SAMPLE]

    own = recent(own)
    for creator_id, posts in sorted(peers.items()):
        relation = relations.get(creator_id, {})
        item: dict[str, Any] = {
            "creator_id": creator_id, "display_name": profiles.get(creator_id, {}).get(
                "display_name", creator_id),
            "relation": relation.get("relation", "pending"),
            "reason": relation.get("selection_reason", "尚无正文报告确认同定位"),
        }
        category = {"same_position": "confirmed", "writing_reference": "writing_references",
                    "not_comparable": "excluded"}.get(item["relation"], "pending")
        if category == "confirmed":
            current = recent(posts)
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
            item["sample_note"] = (
                "近期同体裁公开样本，未知日期/体裁未计入。" if item["strata"]
                else "缺少双方近期同体裁样本，暂不比较公开表现。")
        result[category].append(item)
    if result["confirmed"]:
        result["status"] = "ready"
    result["pending_count"] = len(result["pending"])
    result["pending"] = result["pending"][:20]
    return result
