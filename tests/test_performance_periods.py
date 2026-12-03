"""Account reporting periods never come from subtracting post cumulative totals."""
from datetime import date
from typing import Any

import pytest

from rednote_creator.performance_periods import build_period_analysis


def account(start: str, end: str, views: int, **metrics: Any) -> dict[str, Any]:
    return {"period_start": start, "period_end": end, "observed_at": end + "T23:59:59+08:00",
            "source_url": "https://creator.xiaohongshu.com/new/home",
            "metrics": {"views": {"value": views, "as_of": None, "cadence": "daily"}, **metrics}}


def post(note: str, published: str | None, views: int, topic: str = "工作") -> dict[str, Any]:
    return {"note_id": note, "published_at": published, "topic": topic, "title": note,
            "content_type": "image", "visibility": "public", "observed_at": "2026-02-01T00:00:00Z",
            "metrics": {"views": {"value": views, "as_of": "2026-02-01T00:00:00Z"}}}


def test_default_uses_saved_account_period_not_today_or_post_cumulative_totals() -> None:
    posts = [post("one", "2026-01-04T00:00:00Z", 8000)]
    current = account("2026-01-01", "2026-01-07", 25)
    result = build_period_analysis(posts, {}, [current])
    assert result["account_period"] == {"start": "2026-01-01", "end": "2026-01-07"}
    assert result["period"] == {"start": "2026-01-04", "end": "2026-01-04"}
    assert result["account"]["current"]["metrics"]["views"]["value"] == 25
    assert result["comparison"]["account"]["totals"]["views"]["value"] == 8000
    assert result["account"]["metrics"]["views"]["delta"] is None


def test_only_exact_adjacent_equal_length_periods_are_compared_not_added() -> None:
    previous = account("2025-12-25", "2025-12-31", 10)
    overlap = account("2025-12-31", "2026-01-06", 1000)
    wrong_length = account("2025-12-01", "2025-12-31", 2000)
    current = account("2026-01-01", "2026-01-07", 25)
    result = build_period_analysis([], {}, [previous, overlap, wrong_length, current])
    assert result["account"]["previous"] == previous
    metric = result["account"]["metrics"]["views"]
    assert metric["delta"] == 15 and metric["relative_change"] == 1.5
    missing = build_period_analysis([], {}, [overlap, wrong_length, current])
    assert missing["account"]["previous"] is None
    assert missing["account"]["metrics"]["views"]["delta"] is None


def test_repeated_same_period_uses_latest_receipt_once() -> None:
    first = account("2026-01-01", "2026-01-07", 25)
    newer = {**first, "observed_at": "2026-01-09T00:00:00Z", "metrics": {
        "views": {"value": 26, "as_of": None, "cadence": "daily"}}}
    result = build_period_analysis([], {}, [newer, first])
    assert result["account"]["metrics"]["views"]["current"]["value"] == 26
    assert len(result["available_periods"]) == 1


def test_zero_missing_and_stock_counts_keep_their_meaning() -> None:
    previous = account("2025-12-25", "2025-12-31", 0, followers={"value": 100})
    current = account("2026-01-01", "2026-01-07", 0, followers={"value": 120},
                      net_followers={"value": -2})
    metrics = build_period_analysis([], {}, [previous, current])["account"]["metrics"]
    assert metrics["views"]["delta"] == 0 and metrics["views"]["relative_change"] is None
    assert metrics["followers"]["delta"] is None
    assert metrics["net_followers"]["previous"] is None
    assert metrics["net_followers"]["current"]["value"] == -2
    incompatible = {**previous, "source_url": "https://creator.xiaohongshu.com/another"}
    assert build_period_analysis([], {}, [incompatible, current])["account"]["metrics"]["views"][
        "delta"] is None


def test_publication_period_is_shanghai_time_and_topics_cover_selected_public_posts() -> None:
    posts = [post("in", "2026-01-01T16:00:00Z", 10),
             post("out", "2026-01-01T15:59:59Z", 90),
             post("other", "2026-01-02T12:00:00Z", 20, "生活"),
             post("unknown", None, 500),
             {**post("private", "2026-01-02T12:00:00Z", 999), "visibility": "private"}]
    result = build_period_analysis(posts, {}, [], date(2026, 1, 2), date(2026, 1, 2))
    assert result["publications"]["note_ids"] == ["in", "other"]
    assert result["publications"]["unknown_publication_count"] == 1
    assert result["publications"]["previous_post_count"] == 1
    assert sum(p["post_count"] for p in result["comparison"]["topics"]) == 2
    assert sum(p["totals"]["views"]["value"] for p in result["comparison"]["topics"]) == 30
    assert result["account"]["status"] == "missing"


def test_without_official_period_default_remains_entire_saved_history() -> None:
    posts = [post("old", "2025-01-01T00:00:00Z", 40),
             post("new", "2026-01-01T00:00:00Z", 20)]
    result = build_period_analysis(posts, {}, [])
    assert result["period"] == result["history_period"]
    assert result["period"] == {"start": "2025-01-01", "end": "2026-01-01"}
    assert result["publications"]["post_count"] == 2
    assert result["account"]["metrics"] == {}


def test_incomplete_or_reversed_period_rejected() -> None:
    with pytest.raises(ValueError):
        build_period_analysis([], {}, [], date(2026, 1, 2), None)
    with pytest.raises(ValueError):
        build_period_analysis([], {}, [], date(2026, 1, 2), date(2026, 1, 1))


def test_previously_observed_topic_remains_visible_when_current_period_has_no_seen_posts() -> None:
    posts = [post("before", "2026-01-01T00:00:00Z", 50, "旅行")]
    result = build_period_analysis(posts, {}, [], date(2026, 1, 2), date(2026, 1, 2))
    topic = result["comparison"]["topics"][0]
    assert topic["topic"] == "旅行"
    assert topic["post_count"] == 0 and topic["previous_post_count"] == 1
    assert topic["totals"] == {}  # A past post's lifetime total is not this period's traffic.


def test_latest_account_period_without_new_posts_does_not_hide_historical_topics() -> None:
    posts = [post("work", "2026-06-08T00:00:00Z", 400),
             post("life", "2026-11-05T00:00:00Z", 20, "生活")]
    latest = account("2026-11-26", "2026-12-02", 53)
    result = build_period_analysis(posts, {}, [latest])
    assert result["mode"] == "history"
    assert result["account_period"] == {"start": "2026-11-26", "end": "2026-12-02"}
    assert result["period"] == {"start": "2026-06-08", "end": "2026-11-05"}
    assert result["account"]["current"]["metrics"]["views"]["value"] == 53
    assert result["publications"]["post_count"] == 2
    assert len(result["comparison"]["topics"]) == 2
    selected = build_period_analysis(posts, {}, [latest], date(2026, 11, 26), date(2026, 12, 2))
    assert selected["mode"] == "selected"
    assert selected["publications"]["post_count"] == 0
    assert selected["account"]["current"]["metrics"]["views"]["value"] == 53


def test_default_history_keeps_undated_posts_but_explicit_period_excludes_them() -> None:
    posts = [post("dated", "2026-01-02T00:00:00Z", 10), post("undated", None, 20)]
    history = build_period_analysis(posts, {}, [])
    assert history["publications"]["post_count"] == 2
    assert history["comparison"]["account"]["totals"]["views"]["value"] == 30
    selected = build_period_analysis(posts, {}, [], date(2026, 1, 2), date(2026, 1, 2))
    assert selected["publications"]["post_count"] == 1
    assert selected["publications"]["unknown_publication_count"] == 1
