"""Cumulative contribution is separate from measured change in a fixed cohort."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from rednote_creator.performance_comparison import build_comparison

FIRST = "2026-01-01T02:00:00+00:00"
LAST = "2026-01-04T03:00:00+00:00"


def post(note: str, value: float, cutoff: str | None = LAST, **overrides: Any) -> dict[str, Any]:
    return {
        "note_id": note,
        "title": f"合成稿件{note}",
        "topic": "工作日记",
        "topic_source": "manual",
        "visibility": "public",
        "content_type": "image",
        "published_at": "2025-12-20T00:00:00Z",
        "observed_at": LAST,
        "metrics": {"views": {"value": value, "as_of": cutoff}},
        "milestones": {"1": {"status": "missing", "metrics": {}}},
        **overrides,
    }


def test_baseline_uses_all_nonprivate_history_without_requiring_today() -> None:
    one, two, hidden = post("a", 100), post("b", 200, None), post("c", 900, visibility="private")
    one["metrics"].update(avg_watch_seconds={"value": 20}, cover_ctr={"value": 0.2})
    result = build_comparison([one, two, hidden], {p["note_id"]: [p] for p in [one, two, hidden]})
    account = result["account"]
    assert account["post_count"] == 2 and account["private_posts_excluded"] == 1
    assert account["totals"]["views"]["value"] == 300
    assert account["totals"]["views"]["mixed_cutoffs"]
    assert "avg_watch_seconds" not in account["totals"]
    assert "cover_ctr" not in account["totals"]
    assert account["change"]["status"] == "baseline"
    assert [p["note_id"] for p in result["posts"]] == ["a", "b"]


def test_topic_contribution_keeps_zero_missing_and_attributed_follows_distinct() -> None:
    one, two, three = post("a", 100), post("b", 300, topic="生活"), post("c", 0, topic="生活")
    one["metrics"]["follows"] = {"value": 0, "as_of": None}
    two["metrics"]["follows"] = {"value": 5, "as_of": None}
    result = build_comparison([one, two, three], {})
    topics = {p["topic"]: p for p in result["topics"]}
    assert topics["工作日记"]["totals"]["views"]["share_of_account"] == 0.25
    assert topics["生活"]["totals"]["views"]["share_of_account"] == 0.75
    assert result["account"]["totals"]["follows"]["value"] == 5
    assert result["account"]["totals"]["follows"]["count"] == 2
    assert result["account"]["totals"]["follows"]["missing_count"] == 1
    assert topics["工作日记"]["totals"]["follows"]["share_of_account"] == 0


def test_changes_use_only_shared_notes_not_new_coverage_or_missing_endpoints() -> None:
    old = post("a", 100, FIRST, observed_at=FIRST)
    new = post("a", 150)
    added = post("b", 500, topic="生活")
    vanished = post("c", 900, FIRST, observed_at=FIRST)
    result = build_comparison(
        [new, added, vanished], {"a": [old, new], "b": [added], "c": [vanished]}
    )
    assert result["account"]["totals"]["views"]["value"] == 1550
    change = result["account"]["change"]
    metric = change["metrics"]["views"]
    assert change["status"] == "available"
    assert metric["count"] == 1 and metric["delta"] == 50
    assert metric["before"] == 100 and metric["after"] == 150
    assert metric["excluded_reasons"] == {"missing_at_start": 1, "missing_at_end": 1}
    assert change["from_day"] == "2026-01-01" and change["to_day"] == "2026-01-04"
    assert result["topics"][1]["change"]["status"] == "baseline"


def test_new_topic_uses_its_own_observation_range_and_fixed_endpoint_cohort() -> None:
    second_day = "2026-01-02T03:00:00+00:00"
    old_topic = post("a", 100, FIRST, observed_at=FIRST)
    first = post("b", 10, second_day, observed_at=second_day, topic="新主题")
    last = post("b", 30, topic="新主题")
    added = post("c", 99, topic="新主题")
    result = build_comparison(
        [old_topic, last, added], {"a": [old_topic], "b": [first, last], "c": [added]}
    )
    assert result["account"]["change"]["from_day"] == "2026-01-01"
    assert result["account"]["change"]["status"] == "insufficient"
    topic = next(item for item in result["topics"] if item["topic"] == "新主题")
    change = topic["change"]
    assert change["status"] == "available"
    assert change["from_day"] == "2026-01-02" and change["to_day"] == "2026-01-04"
    assert change["from_observed_at"] == second_day and change["to_observed_at"] == LAST
    assert change["metrics"]["views"]["delta"] == 20
    assert change["metrics"]["views"]["count"] == 1
    assert change["metrics"]["views"]["excluded_reasons"] == {"missing_at_start": 1}


def test_topic_range_ignores_later_other_topic_and_still_requires_known_cutoffs() -> None:
    second_day, later_day = "2026-01-02T03:00:00+00:00", "2026-01-05T03:00:00+00:00"
    old_topic = post("a", 100, FIRST, observed_at=FIRST)
    other_latest = post("a", 150, later_day, observed_at=later_day)
    first = post("b", 10, second_day, observed_at=second_day, topic="新主题")
    last = post("b", 30, None, topic="新主题")
    result = build_comparison(
        [other_latest, last], {"a": [old_topic, other_latest], "b": [first, last]}
    )
    assert result["account"]["change"]["to_day"] == "2026-01-05"
    change = next(item["change"] for item in result["topics"] if item["topic"] == "新主题")
    assert change["from_day"] == "2026-01-02" and change["to_day"] == "2026-01-04"
    assert change["to_observed_at"] == LAST
    assert change["status"] == "insufficient"
    assert change["metrics"]["views"]["delta"] is None
    assert change["metrics"]["views"]["excluded_reasons"] == {"unknown_cutoff": 1}


def test_unknown_equal_and_reversed_cutoffs_do_not_invent_growth() -> None:
    starts = [post(note, 10, FIRST, observed_at=FIRST) for note in ("unknown", "equal", "reverse")]
    ends = [
        post("unknown", 20, None),
        post("equal", 20, FIRST),
        post("reverse", 20, "2025-12-31T00:00:00+00:00"),
    ]
    result = build_comparison(
        ends, {p["note_id"]: [p, q] for p, q in zip(starts, ends, strict=True)}
    )
    assert result["account"]["totals"]["views"]["value"] == 60
    change = result["account"]["change"]
    assert change["status"] == "insufficient"
    assert change["metrics"]["views"]["delta"] is None
    assert change["metrics"]["views"]["excluded_reasons"] == {
        "unknown_cutoff": 1,
        "cutoff_not_advanced": 2,
    }


def test_decreases_are_platform_revisions_not_clamped_or_counted_as_growth() -> None:
    first, last = post("a", 100, FIRST, observed_at=FIRST), post("a", 90)
    metric = build_comparison([last], {"a": [first, last]})["account"]["change"]["metrics"]["views"]
    assert metric["delta"] == -10 and metric["negative_changes"] == 1


def test_same_local_day_uses_last_observation_and_does_not_mutate_history() -> None:
    early = post("a", 100, "2026-01-01T00:00:00Z", observed_at="2026-01-01T00:00:00Z")
    later = post("a", 120, FIRST, observed_at="2026-01-01T10:00:00+08:00")
    final = post("a", 150)
    histories = {"a": [final, later, early]}
    untouched = deepcopy(histories)
    result = build_comparison([final], histories)
    assert result["account"]["observation_days"] == 2
    metric = result["account"]["change"]["metrics"]["views"]
    assert metric["before"] == 120 and metric["delta"] == 30
    assert result["account"]["first_observed_at"] == "2026-01-01T00:00:00+00:00"
    assert histories == untouched


def test_post_rows_preserve_format_topic_and_missing_same_age_evidence() -> None:
    one = post("a", 10, topic="人工主题", content_type="video")
    two = post("b", 20, visibility="unknown")
    rows = build_comparison([one, two], {})["posts"]
    assert rows[0]["topic"] == "人工主题" and rows[0]["content_type"] == "video"
    assert rows[0]["milestones"]["1"] == {"status": "missing", "metrics": {}}
    assert len(rows) == 2


def test_timezone_equivalent_cutoffs_are_not_mislabelled_mixed() -> None:
    one, two = post("a", 10, LAST), post("b", 20, "2026-01-04T11:00:00+08:00")
    metric = build_comparison([one, two], {})["account"]["totals"]["views"]
    assert not metric["mixed_cutoffs"]
    assert metric["as_of"] == LAST


def test_empty_account_has_an_explicit_empty_baseline() -> None:
    result = build_comparison([], {})
    assert result["account"]["post_count"] == 0
    assert result["account"]["totals"] == {}
    assert result["account"]["change"]["status"] == "baseline"
    assert result["topics"] == [] and result["posts"] == []
