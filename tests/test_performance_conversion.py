"""Synthetic conversion evidence must never combine incompatible denominators."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from rednote_creator.performance_conversion import build_conversion, exposure_band, pair

PUB = datetime(2026, 1, 1, 15, 59, tzinfo=UTC)
CUTOFF = PUB + timedelta(days=7)
NOW = PUB + timedelta(days=10)


def post(
    note_id: str, topic: str = "日记", impressions: int = 2000, follows: int = 4, **changes: Any
) -> dict[str, Any]:
    return {
        "note_id": note_id,
        "title": note_id,
        "topic": topic,
        "content_type": "image",
        "visibility": "unknown",
        "published_at": PUB.isoformat(),
        "observed_at": (CUTOFF + timedelta(hours=2)).isoformat(),
        "metrics": {
            "impressions": {"value": impressions, "as_of": CUTOFF.isoformat()},
            "follows": {"value": follows, "as_of": CUTOFF.isoformat()},
        },
        **changes,
    }


def analyze(posts: list[dict[str, Any]]) -> dict[str, Any]:
    return build_conversion(posts, {p["note_id"]: [p] for p in posts}, NOW)


def test_exact_cutoff_match_accepts_equivalent_timezone_and_real_zero_follows() -> None:
    p = post("a", follows=0)
    p["metrics"]["follows"]["as_of"] = "2026-01-08T23:59:00+08:00"
    result = pair(p, p)
    assert result["status"] == "available"
    assert result["per_1000"] == 0
    assert result["age_hours"] == 168


@pytest.mark.parametrize(
    "change,code",
    [
        ("missing_follows", "missing_follows"),
        ("unknown_cutoff", "unknown_cutoff"),
        ("mismatch", "cutoff_mismatch"),
        ("zero", "zero_exposure"),
        ("private", "private"),
    ],
)
def test_unusable_metrics_excluded_not_filled_with_zero(change: str, code: str) -> None:
    p = post("a")
    if change == "missing_follows":
        p["metrics"].pop("follows")
        p["metrics"]["net_followers"] = {"value": 5, "as_of": CUTOFF.isoformat()}
    elif change == "unknown_cutoff":
        p["metrics"]["follows"]["as_of"] = None
    elif change == "mismatch":
        p["metrics"]["follows"]["as_of"] = (CUTOFF + timedelta(seconds=1)).isoformat()
    elif change == "zero":
        p["metrics"]["impressions"]["value"] = 0
    else:
        p["visibility"] = "private"
    result = pair(p, p)
    assert result["status"] == "excluded" and result["per_1000"] is None
    assert code in result["reason_codes"]


def test_summary_separates_weighted_average_post_median_and_exposure_concentration() -> None:
    a, b, c = (
        post("a", impressions=1000, follows=10),
        post("b", impressions=9000, follows=0),
        post("c"),
    )
    c["metrics"]["follows"]["as_of"] = None
    report = analyze([a, b, c])
    group = next(g for g in report["topics"] if g["window"] == "d7")
    assert group["weighted_per_1000"] == 1
    assert group["median_per_1000"] == 5
    assert group["valid_count"] == 2 and group["excluded_count"] == 1
    assert group["impressions"] == 10000 and group["attributed_follows"] == 10
    assert group["max_post_exposure_share"] == {"note_id": "b", "share": 0.9}
    assert any(r["code"] == "unknown_cutoff" and r["count"] == 1 for r in group["excluded_reasons"])


@pytest.mark.parametrize(
    "value,expected",
    [
        (0, "lt1000"),
        (999, "lt1000"),
        (1000, "1000_4999"),
        (4999, "1000_4999"),
        (5000, "5000_19999"),
        (19999, "5000_19999"),
        (20000, "ge20000"),
    ],
)
def test_exposure_band_boundaries(value: int, expected: str) -> None:
    assert exposure_band(value) == expected


def test_strata_need_same_format_age_band_and_three_posts_per_topic() -> None:
    posts = [post(f"diary{i}", follows=2) for i in range(3)]
    posts += [post(f"method{i}", topic="方法", follows=6) for i in range(3)]
    # This group's larger ratio has insufficient evidence and must never win.
    posts += [post("small", topic="生活", follows=100)]
    report = analyze(posts)
    d7 = next(s for s in report["strata"] if s["window"] == "d7")
    assert d7["status"] == "candidate" and d7["candidate_topics"] == ["方法"]
    current = next(s for s in report["strata"] if s["window"] == "current")
    assert current["status"] == "descriptive_only" and current["candidate_topics"] == []
    for p in posts[3:6]:
        p["content_type"] = "video"
    assert not any(s["status"] == "candidate" for s in analyze(posts)["strata"])
    for p in posts[3:6]:
        p["content_type"] = "image"
        p["metrics"]["impressions"]["value"] = 5000
    assert not any(s["status"] == "candidate" for s in analyze(posts)["strata"])


def test_pair_selection_uses_earliest_joint_cutoff_within_exact_age_window() -> None:
    latest = post("a")
    latest["metrics"]["follows"]["as_of"] = None
    earlier = post("a", follows=3)
    before = post("a", follows=100)
    for m in before["metrics"].values():
        m["as_of"] = (CUTOFF - timedelta(seconds=1)).isoformat()
    later = post("a", follows=8)
    for m in later["metrics"].values():
        m["as_of"] = (CUTOFF + timedelta(hours=2)).isoformat()
    report = build_conversion([latest], {"a": [before, later, earlier, latest]}, NOW)
    assert latest["conversion"]["current"]["status"] == "excluded"
    assert latest["conversion"]["d7"]["attributed_follows"] == 3
    assert latest["conversion"]["d7"]["age_hours"] == 168
    assert report["topics"][0]["window"] == "current"


def test_missed_windows_never_use_lifetime_exposure_band_and_pending_is_distinct() -> None:
    p = post("a")
    for m in p["metrics"].values():
        m["as_of"] = (PUB + timedelta(days=8)).isoformat()
    analyze([p])
    assert p["conversion"]["d7"]["status"] == "excluded"
    assert p["conversion"]["d7"]["exposure_band"] is None
    assert "missing_window" in p["conversion"]["d7"]["reason_codes"]
    build_conversion([p], {"a": [p]}, PUB + timedelta(days=2))
    assert p["conversion"]["d3"]["status"] == "pending"


def test_no_data_has_null_rates_and_does_not_create_rankings() -> None:
    p = post("a")
    p["metrics"]["follows"]["as_of"] = None
    report = analyze([p])
    assert all(g["weighted_per_1000"] is None for g in report["topics"])
    assert all(g["median_per_1000"] is None for g in report["topics"])
    assert all(not s["candidate_topics"] for s in report["strata"])
    assert build_conversion([], {}, NOW)["topics"] == []
