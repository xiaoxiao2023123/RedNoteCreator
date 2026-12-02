"""Evidence-only attributed follows per exposure, with comparable post-age strata."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from statistics import median
from typing import Any

WINDOWS = (
    {"key": "current", "label": "当前累计（不同龄，仅描述）"},
    {"key": "d1", "label": "D1（24至不足48小时）"},
    {"key": "d3", "label": "D3（72至不足96小时）"},
    {"key": "d7", "label": "D7（168至不足192小时）"},
)
BANDS = (
    {"key": "lt1000", "label": "少于1,000曝光"},
    {"key": "1000_4999", "label": "1,000至4,999曝光"},
    {"key": "5000_19999", "label": "5,000至19,999曝光"},
    {"key": "ge20000", "label": "至少20,000曝光"},
)
REASONS = {
    "private": "仅自己可见的稿件不参与比较",
    "missing_impressions": "缺少稿件曝光数",
    "missing_follows": "缺少笔记归因关注数（不能用账号净增替代）",
    "unknown_cutoff": "曝光或归因关注的截止时间未知",
    "cutoff_mismatch": "曝光与归因关注的截止时间不一致",
    "zero_exposure": "曝光为0，不能计算比率",
    "invalid_value": "指标不是有效的非负次数",
    "unknown_publication": "真实发布时间未知，不能确定稿件年龄",
    "missing_window": "没有落在该稿龄窗口内的有效同截止时间数据",
    "pending": "尚未到达该稿龄窗口",
}
MINIMUM_POSTS = 3


def timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo else None
    except ValueError:
        return None


def exposure_band(value: float | None) -> str | None:
    if value is None or value < 0:
        return None
    for bound, key in ((1000, "lt1000"), (5000, "1000_4999"), (20000, "5000_19999")):
        if value < bound:
            return key
    return "ge20000"


def number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 and value == int(value) else None


def excluded(
    codes: list[str],
    impressions: float | None = None,
    follows: float | None = None,
    status: str = "excluded",
) -> dict[str, Any]:
    codes = list(dict.fromkeys(codes))
    return {
        "status": status,
        "per_1000": None,
        "impressions": impressions,
        "attributed_follows": follows,
        "as_of": None,
        "observed_at": None,
        "age_hours": None,
        "reason_codes": codes,
        "reason": "；".join(REASONS[code] for code in codes),
        "exposure_band": exposure_band(impressions),
    }


def pair(post: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    if post.get("visibility") == "private":
        return excluded(["private"])
    metrics = observation.get("metrics", {})
    impressions = metrics.get("impressions")
    follows = metrics.get("follows")  # Deliberately never reads account net_followers.
    missing = (["missing_impressions"] if impressions is None else []) + (
        ["missing_follows"] if follows is None else []
    )
    denominator = number(impressions.get("value")) if impressions else None
    numerator = number(follows.get("value")) if follows else None
    if missing:
        return excluded(missing, denominator, numerator)
    if denominator is None or numerator is None:
        return excluded(["invalid_value"], denominator, numerator)
    if denominator == 0:
        return excluded(["zero_exposure"], denominator, numerator)
    exposure_time = timestamp(impressions.get("as_of"))
    follows_time = timestamp(follows.get("as_of"))
    if exposure_time is None or follows_time is None:
        return excluded(["unknown_cutoff"], denominator, numerator)
    if exposure_time != follows_time:
        return excluded(["cutoff_mismatch"], denominator, numerator)
    published = timestamp(post.get("published_at"))
    age = (exposure_time - published).total_seconds() / 3600 if published else None
    return {
        "status": "available",
        "per_1000": numerator / denominator * 1000,
        "impressions": denominator,
        "attributed_follows": numerator,
        "as_of": exposure_time.isoformat(),
        "observed_at": observation.get("observed_at"),
        "age_hours": age,
        "reason_codes": [],
        "reason": "两指标截止时间一致",
        "exposure_band": exposure_band(denominator),
    }


def post_conversion(
    post: dict[str, Any], history: list[dict[str, Any]], now: datetime
) -> dict[str, Any]:
    result = {"current": pair(post, post)}
    published = timestamp(post.get("published_at"))
    pairs = [pair(post, observation) for observation in history]
    for day in (1, 3, 7):
        window = f"d{day}"
        if post.get("visibility") == "private":
            result[window] = excluded(["private"])
        elif published is None:
            result[window] = excluded(["unknown_publication"])
        elif (now - published).total_seconds() < day * 86400:
            result[window] = excluded(["pending"], status="pending")
        else:
            eligible = [
                p
                for p in pairs
                if p["status"] == "available" and day * 24 <= p["age_hours"] < (day + 1) * 24
            ]
            if eligible:
                result[window] = min(
                    eligible, key=lambda p: (p["age_hours"], p["observed_at"] or "")
                )
            else:
                codes = ["missing_window"]
                if not any(p["status"] == "available" for p in pairs):
                    codes.extend(code for p in pairs for code in p["reason_codes"])
                # An out-of-window lifetime exposure is not an exposure band for D7.
                result[window] = excluded(codes)
    return result


def summary(topic: str, kind: str, window: str, members: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [
        (p, p["conversion"][window])
        for p in members
        if p["conversion"][window]["status"] == "available"
    ]
    reasons: Counter[str] = Counter()
    for post in members:
        reasons.update(post["conversion"][window]["reason_codes"])
    impressions = sum(metric["impressions"] for _, metric in valid)
    follows = sum(metric["attributed_follows"] for _, metric in valid)
    largest = max(valid, key=lambda item: item[1]["impressions"]) if valid else None
    return {
        "topic": topic,
        "content_type": kind,
        "window": window,
        "post_count": len(members),
        "valid_count": len(valid),
        "excluded_count": len(members) - len(valid),
        "excluded_reasons": [
            {"code": code, "label": REASONS[code], "count": count}
            for code, count in sorted(reasons.items())
        ],
        "impressions": impressions if valid else None,
        "attributed_follows": follows if valid else None,
        "weighted_per_1000": follows / impressions * 1000 if valid else None,
        "median_per_1000": median(metric["per_1000"] for _, metric in valid) if valid else None,
        "max_post_exposure_share": {
            "note_id": largest[0]["note_id"],
            "share": largest[1]["impressions"] / impressions,
        }
        if largest
        else None,
        "note_ids": [post["note_id"] for post, _ in valid],
    }


def build_conversion(
    posts: list[dict[str, Any]], histories: dict[str, list[dict[str, Any]]], now: datetime
) -> dict[str, Any]:
    """Attach per-post results and return summaries; no model or platform requests."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    strata: dict[tuple[str, str, str], dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for post in posts:
        post["conversion"] = post_conversion(post, histories.get(post["note_id"], []), now)
        groups[post["topic"], post["content_type"]].append(post)
        for window_info in WINDOWS:
            key = window_info["key"]
            band = post["conversion"][key]["exposure_band"]
            if band is not None:
                strata[post["content_type"], key, band][post["topic"]].append(post)
    topics = [
        summary(topic, kind, window["key"], members)
        for (topic, kind), members in sorted(groups.items())
        for window in WINDOWS
    ]
    comparisons = []
    labels = {band["key"]: band["label"] for band in BANDS}
    for (kind, window, band), grouped in sorted(strata.items()):
        summaries = [
            summary(topic, kind, window, members) for topic, members in sorted(grouped.items())
        ]
        qualified = [s for s in summaries if s["valid_count"] >= MINIMUM_POSTS]
        status, candidates = "insufficient", []
        conclusion = "同体裁、同稿龄窗口、同曝光档至少两个主题各需3篇有效稿件；目前证据不足。"
        if window == "current":
            status = "descriptive_only"
            conclusion = "当前累计稿件年龄不同，只描述已观察数据，不据此判断相同曝光下谁更易涨粉。"
        elif kind == "unknown":
            conclusion = "稿件体裁尚未核实，不能作为同体裁比较。"
        elif len(qualified) >= 2:
            highest = max(s["weighted_per_1000"] for s in qualified)
            winners = [s for s in qualified if s["weighted_per_1000"] == highest]
            if len(winners) == len(qualified):
                conclusion = "有效主题的加权每千曝光归因关注相同，暂未观察到方向差异。"
            else:
                status = "candidate"
                candidates = [s["topic"] for s in winners]
                conclusion = (
                    f"{window.upper()}、{labels[band]}的有效样本中，"
                    f"{'、'.join(candidates)}的加权每千曝光归因关注较高（{highest:.2f}）。"
                    "可作为下一轮选题候选；曝光档不是精确等量，不能推断题材造成涨粉。"
                )
        comparisons.append(
            {
                "content_type": kind,
                "window": window,
                "exposure_band": band,
                "exposure_label": labels[band],
                "topics": summaries,
                "status": status,
                "conclusion": conclusion,
                "candidate_topics": candidates,
            }
        )
    return {
        "metric_label": "每千曝光归因关注",
        "formula": "笔记归因关注数 ÷ 曝光数 × 1000",
        "minimum_posts": MINIMUM_POSTS,
        "windows": list(WINDOWS),
        "bands": list(BANDS),
        "topics": topics,
        "strata": comparisons,
        "limitations": [
            "只有同一观察中曝光与笔记归因关注截止时间均已知且完全一致才计算。",
            "归因关注不是账号净增；不从账号粉丝变化反推单篇关注。",
            "曝光档是粗分层，不是精确相同曝光；流量来源、受众和发布环境仍可能不同。",
            "D1/D3/D7使用窗口内最早有效配对，请以该比率展示的截止时间和实际稿龄为准。",
            "每主题3篇只是候选提示门槛，不代表统计显著或因果结论。",
        ],
    }
