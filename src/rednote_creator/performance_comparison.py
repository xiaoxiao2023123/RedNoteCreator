"""Account contribution and fixed-cohort changes from existing cumulative observations."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

COUNT_METRICS = ("impressions", "views", "likes", "collects", "comments", "shares", "follows")
LOCAL = ZoneInfo("Asia/Shanghai")
BASIS = (
    "总量为已采集非私密稿件各自最新累计次数之和，不是当天新增、去重人数或完整账号历史。"
    "主题贡献按当前主题归类；归因关注合计不等于账号净增。"
    "账号和各主题分别比较自身首末真实观察日的共同稿件，同一指标须有已知且递增的截止时间；"
    "新增采集覆盖不作为增长，负变化可能来自平台修正。D1/D3/D7按原同稿龄窗口展示。"
)


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    result = datetime.fromisoformat(value)
    return result.astimezone(UTC) if result.tzinfo else None


def _range(values: list[datetime | None]) -> dict[str, Any]:
    known = [value for value in values if value is not None]
    unique = set(values)
    common = next(iter(unique)) if len(unique) == 1 else None
    return {
        "as_of": common.isoformat() if common else None,
        "mixed_cutoffs": len(unique) > 1 or None in unique,
        "as_of_start": min(known).isoformat() if known else None,
        "as_of_end": max(known).isoformat() if known else None,
    }


def _totals(posts: list[dict[str, Any]]) -> dict[str, Any]:
    result = {}
    for key in COUNT_METRICS:
        records = [post["metrics"][key] for post in posts if key in post["metrics"]]
        if records:
            result[key] = {
                "value": sum(record["value"] for record in records),
                "count": len(records),
                "missing_count": len(posts) - len(records),
                **_range([_time(record.get("as_of")) for record in records]),
            }
    return result


def _changes(
    posts: list[dict[str, Any]],
    days: list[str],
    daily: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    first, last = (daily[days[0]], daily[days[-1]]) if days else ({}, {})
    result: dict[str, Any] = {
        "status": "baseline" if len(days) < 2 else "insufficient",
        "from_day": days[0] if days else None,
        "to_day": days[-1] if days else None,
        "from_observed_at": min((p["observed_at"] for p in first.values()), default=None),
        "to_observed_at": max((p["observed_at"] for p in last.values()), default=None),
        "metrics": {},
    }
    if len(days) < 2:
        return result
    for key in COUNT_METRICS:
        pairs: list[tuple[dict[str, Any], dict[str, Any], datetime, datetime]] = []
        excluded: Counter[str] = Counter()
        for post in posts:
            before = first.get(post["note_id"], {}).get("metrics", {}).get(key)
            after = last.get(post["note_id"], {}).get("metrics", {}).get(key)
            if before is None or after is None:
                excluded["missing_at_start" if before is None else "missing_at_end"] += 1
                continue
            start, end = _time(before.get("as_of")), _time(after.get("as_of"))
            if start is None or end is None:
                excluded["unknown_cutoff"] += 1
            elif end <= start:
                excluded["cutoff_not_advanced"] += 1
            else:
                pairs.append((before, after, start, end))
        start_range = _range([pair[2] for pair in pairs])
        end_range = _range([pair[3] for pair in pairs])
        before_total = sum(pair[0]["value"] for pair in pairs) if pairs else None
        after_total = sum(pair[1]["value"] for pair in pairs) if pairs else None
        result["metrics"][key] = {
            "before": before_total,
            "after": after_total,
            "delta": sum(pair[1]["value"] - pair[0]["value"] for pair in pairs) if pairs else None,
            "count": len(pairs),
            "excluded_count": len(posts) - len(pairs),
            "excluded_reasons": dict(excluded),
            "from_as_of_start": start_range["as_of_start"],
            "from_as_of_end": start_range["as_of_end"],
            "to_as_of_start": end_range["as_of_start"],
            "to_as_of_end": end_range["as_of_end"],
            "mixed_cutoffs": start_range["mixed_cutoffs"] or end_range["mixed_cutoffs"],
            "negative_changes": sum(pair[1]["value"] < pair[0]["value"] for pair in pairs),
        }
    if any(metric["count"] for metric in result["metrics"].values()):
        result["status"] = "available"
    return result


def build_comparison(
    posts: list[dict[str, Any]],
    histories: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    public = [post for post in posts if post.get("visibility") != "private"]
    daily: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    first_observed: datetime | None = None
    last_observed: datetime | None = None
    for post in public:
        for snapshot in histories.get(post["note_id"], []):
            observed = _time(snapshot.get("observed_at"))
            if observed is None or snapshot.get("visibility") == "private":
                continue
            first_observed = min(first_observed, observed) if first_observed else observed
            last_observed = max(last_observed, observed) if last_observed else observed
            day = observed.astimezone(LOCAL).date().isoformat()
            previous = daily[day].get(post["note_id"])
            previous_time = _time(previous["observed_at"]) if previous else None
            if previous_time is None or observed > previous_time:
                daily[day][post["note_id"]] = {**snapshot, "observed_at": observed.isoformat()}
    days = sorted(daily)
    totals = _totals(public)
    account = {
        "post_count": len(public),
        "private_posts_excluded": len(posts) - len(public),
        "observation_days": len(days),
        "first_observed_at": first_observed.isoformat() if first_observed else None,
        "last_observed_at": last_observed.isoformat() if last_observed else None,
        "totals": totals,
        "change": _changes(public, days, daily),
    }
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in public:
        grouped[post["topic"]].append(post)
    topics = []
    for topic, members in grouped.items():
        member_ids = {post["note_id"] for post in members}
        topic_daily = {}
        for day, snapshots in daily.items():
            selected = {
                note: snapshot for note, snapshot in snapshots.items() if note in member_ids
            }
            if selected:
                topic_daily[day] = selected
        contributions = _totals(members)
        for key, record in contributions.items():
            total = totals[key]["value"]
            record["share_of_account"] = record["value"] / total if total else None
        topics.append(
            {
                "topic": topic,
                "post_count": len(members),
                "content_types": sorted({p["content_type"] for p in members}),
                "totals": contributions,
                "change": _changes(members, sorted(topic_daily), topic_daily),
            }
        )
    rows = [
        {
            key: post.get(key)
            for key in (
                "note_id",
                "title",
                "topic",
                "topic_source",
                "content_type",
                "published_at",
                "observed_at",
                "metrics",
                "milestones",
            )
        }
        for post in public
    ]
    return {"account": account, "topics": topics, "posts": rows, "basis": BASIS}
