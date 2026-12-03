"""Actual account periods and publications within a selected calendar interval."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from rednote_creator.performance_comparison import build_comparison

LOCAL = ZoneInfo("Asia/Shanghai")


def publication_day(post: dict[str, Any]) -> date | None:
    value = post.get("published_at")
    if not value:
        return None
    timestamp = datetime.fromisoformat(value)
    return timestamp.astimezone(LOCAL).date() if timestamp.tzinfo else None


def build_period_analysis(
    posts: list[dict[str, Any]], histories: dict[str, list[dict[str, Any]]],
    account_history: list[dict[str, Any]], start: date | None = None, end: date | None = None,
) -> dict[str, Any]:
    if (start is None) != (end is None) or (start and end and start > end):
        raise ValueError("请选择完整且起止顺序正确的分析时段")
    public = [p for p in posts if p.get("visibility") != "private"]
    dated = [(publication_day(p), p) for p in public]
    known_days = [day for day, _ in dated if day is not None]
    windows: dict[tuple[str, str], dict[str, Any]] = {}
    for record in sorted(account_history, key=lambda item: item["observed_at"]):
        windows[record["period_start"], record["period_end"]] = record
    latest = max(windows.values(), key=lambda item: item["observed_at"], default=None)
    explicit_period = start is not None
    if start is None and end is None:
        if known_days:
            start, end = min(known_days), max(known_days)
        elif latest:
            start, end = date.fromisoformat(latest["period_start"]), date.fromisoformat(
                latest["period_end"])
    period = {"start": start.isoformat() if start else None,
              "end": end.isoformat() if end else None}
    previous_start = start - (end - start + timedelta(days=1)) if start and end else None
    previous_end = start - timedelta(days=1) if start else None
    previous_period = {"start": previous_start.isoformat() if previous_start else None,
                       "end": previous_end.isoformat() if previous_end else None}
    account_start, account_end = start, end
    if not explicit_period and latest:
        account_start = date.fromisoformat(latest["period_start"])
        account_end = date.fromisoformat(latest["period_end"])
    account_previous_start = account_start - (account_end - account_start + timedelta(days=1)) \
        if account_start and account_end else None
    account_previous_end = account_start - timedelta(days=1) if account_start else None
    current = windows.get((str(account_start), str(account_end)))
    previous = windows.get((str(account_previous_start), str(account_previous_end)))
    metrics = {}
    for key in sorted(set((current or {}).get("metrics", {})) |
                      set((previous or {}).get("metrics", {}))):
        a = (current or {}).get("metrics", {}).get(key)
        b = (previous or {}).get("metrics", {}).get(key)
        compatible = bool(a is not None and b is not None and key != "followers"
                          and current and previous
                          and current.get("source_url") == previous.get("source_url"))
        metrics[key] = {
            "current": a, "previous": b,
            "delta": a["value"] - b["value"] if compatible else None,
            "relative_change": (a["value"] - b["value"]) / b["value"]
            if compatible and b["value"] > 0 and a["value"] >= 0 else None,
        }
    selected = public if not explicit_period else [
        p for day, p in dated if day is not None and start and end and start <= day <= end]
    older = [p for day, p in dated if day is not None and previous_start and previous_end
             and previous_start <= day <= previous_end]
    comparison = build_comparison(selected, histories)
    older_topics: dict[str, int] = {}
    for post in older:
        older_topics[post["topic"]] = older_topics.get(post["topic"], 0) + 1
    for topic in comparison["topics"]:
        topic["previous_post_count"] = older_topics.get(topic["topic"], 0)
        topic["observed_post_delta"] = topic["post_count"] - topic["previous_post_count"]
    current_topics = {topic["topic"] for topic in comparison["topics"]}
    for topic, count in older_topics.items():
        if topic not in current_topics:
            comparison["topics"].append({
                "topic": topic, "post_count": 0, "previous_post_count": count,
                "observed_post_delta": -count, "totals": {},
                "content_types": sorted({p["content_type"] for p in older if p["topic"] == topic}),
            })
    return {
        "period": period, "previous_period": previous_period,
        "mode": "selected" if explicit_period else "history",
        "account_period": {"start": str(account_start) if account_start else None,
                           "end": str(account_end) if account_end else None},
        "account_previous_period": {
            "start": str(account_previous_start) if account_previous_start else None,
            "end": str(account_previous_end) if account_previous_end else None},
        "latest_account_period": {"start": latest["period_start"], "end": latest["period_end"]}
        if latest else None,
        "history_period": {"start": min(known_days).isoformat() if known_days else None,
                           "end": max(known_days).isoformat() if known_days else None},
        "available_periods": [{"start": key[0], "end": key[1]} for key in sorted(windows)],
        "account": {"current": current, "previous": previous, "metrics": metrics,
                    "status": "available" if current else "missing"},
        "publications": {"post_count": len(selected), "previous_post_count": len(older),
                         "observed_post_delta": len(selected) - len(older),
                         "unknown_publication_count": sum(day is None for day, _ in dated),
                         "note_ids": [p["note_id"] for p in selected]},
        "comparison": comparison,
        "basis": (
            "默认查看最新已保存账号统计周期与全部已采稿件；账号统计期间和稿件发稿范围分开展示。"
            "主动选择日期后，账号整体只使用平台直接提供的对应周期；只与相邻等长且不重叠的已保存周期比较，"
            "不相加滚动周期。主题和稿件按发布时间筛选，显示这些作品各自最新累计表现，"
            "不是时段内发生的流量或互动。已见发稿数受采集覆盖影响；未知日期不计入。"
        ),
    }
