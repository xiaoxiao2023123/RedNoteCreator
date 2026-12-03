"""Synthetic sampling fixtures; no account data or server dependencies."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

import pytest

from rednote_creator import activity
from rednote_creator.sampling import (
    MAX_OWN_SAMPLES,
    MAX_PEER_SAMPLES,
    RECENT_OWN_LIMIT,
    sample_posts,
    select_own_posts,
    title_overview,
)


@pytest.fixture(autouse=True)
def fixed_activity_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 1, 15, tzinfo=UTC))


def note(
    note_id: str, title: str, date: str | None, author: str = "owner", **fields: Any
) -> dict[str, Any]:
    return {
        "note_id": note_id,
        "creator_id": author,
        "title": title,
        "published_at": date,
        "url": f"https://www.xiaohongshu.com/explore/{note_id}",
        **fields,
    }


def test_sample_caps_sources_and_peer_selection() -> None:
    own = [
        note(f"own-{i}", f"AI方法{word}", f"2025-01-0{i + 1}T00:00:00Z")
        for i, word in enumerate(["素材", "检索", "分类", "写作", "调试"])
    ]
    own += [
        note("travel", "露营见闻", "2024-03-01T00:00:00Z"),
        note("food", "烘焙体验", "2024-02-01T00:00:00Z"),
    ]
    peers = {
        author: [
            note(f"{author}-{i}", f"AI评估{word}", f"2025-01-0{i + 1}T00:00:00Z", author)
            for i, word in enumerate(["检索", "表达", "成本"])
        ]
        for author in ["a", "b", "c"]
    }
    peers["unrelated"] = [note("unrelated", "养猫指南", None, "unrelated")]
    result = sample_posts({"display_name": "本人"}, own, peers, {})
    assert len(result) == MAX_OWN_SAMPLES + MAX_PEER_SAMPLES == 11
    assert [post["source_id"] for post in result] == [f"S{i}" for i in range(1, 12)]
    assert [post["role"] for post in result] == ["own"] * 7 + ["peer"] * 4
    assert {post["creator_id"] for post in result[7:]} == {"a", "b"}
    assert result[0]["note_id"] == "own-4"


def test_recent_mode_keeps_only_known_times_and_representative_labels_unknown_supplement() -> None:
    posts = [
        note("unknown", "旅行收纳清单", None),
        note("early", "算法工程实践", "2025-01-01T01:00:00+08:00"),
        note("new", "宠物摄影方法", "2025-01-01T00:00:00Z"),
        note("oldest", "厨房食谱整理", "2024-01-01T00:00:00Z"),
    ]
    result = sample_posts(None, posts, {}, {}, "recent")
    assert [post["note_id"] for post in result] == ["new", "early", "oldest"]
    representative = sample_posts(None, posts, {}, {}, "representative")
    assert representative[-1]["note_id"] == "unknown"
    assert "未知日期" in representative[-1]["sample_reason"]
    assert select_own_posts([posts[0]], "recent") == []


def test_representative_mode_keeps_five_recent_and_adds_uncovered_historical_groups() -> None:
    posts = [note(f"tech{i}", "AI检索流程", f"2025-01-{10 - i:02}T00:00:00Z") for i in range(5)] + [
        note("travel", "露营生活见闻", "2024-02-01T00:00:00Z"),
        note("food", "烘焙体验", "2024-01-01T00:00:00Z"),
    ]
    recent = sample_posts(None, posts, {}, {}, "recent")
    representative = sample_posts(None, posts, {}, {})
    assert len(recent) == RECENT_OWN_LIMIT == 5
    assert [p["note_id"] for p in recent] == [p["note_id"] for p in representative[:5]]
    assert {p["note_id"] for p in representative[5:]} == {"travel", "food"}
    assert all("未覆盖" in p["sample_reason"] for p in representative[5:])


@pytest.mark.parametrize("strategy", ["recent", "representative"])
def test_latest_five_are_not_removed_by_daily_title_deduplication(strategy: str) -> None:
    posts = [
        note(
            str(i), f"202501{10 - i:02} 每日记录 推荐算法工程实践", f"2025-01-{10 - i:02}T00:00:00Z"
        )
        for i in range(6)
    ]
    result = sample_posts(None, posts, {}, {}, strategy)
    assert [post["note_id"] for post in result] == [str(i) for i in range(5)]


def test_sparse_titles_and_shared_tags_do_not_establish_duplicates() -> None:
    posts = [note(str(i), "日记", f"2025-01-0{i + 1}T00:00:00Z", tags=["生活"]) for i in range(7)]
    result = sample_posts(None, posts, {}, {})
    assert len(result) == 5
    assert len({p["title_group_id"] for p in result}) == 5
    assert all("不判重复" in p["title_group"] for p in result)


def test_unknown_dates_stay_unknown_and_order_is_deterministic() -> None:
    posts = [
        note("c", "厨房收纳技巧", None),
        note("a", "野营餐具清单", "invalid"),
        note("b", "算法学习路径", "2025-01-01T00:00:00"),
    ]
    first = sample_posts(None, posts, {}, {})
    assert first == sample_posts(None, list(reversed(posts)), {}, {})
    assert first[0]["note_id"] == "a"
    assert first[0]["published_at"] == "invalid"


def test_body_enrichment_changes_neither_selection_nor_source_ids() -> None:
    own = [note("own", "AI工具评测", "2025-01-01T00:00:00Z")]
    peers = {
        "peer": [note("peer", "AI检索方法", "2025-01-01T00:00:00Z", "peer")],
        "other": [note("other", "陶艺烧制温度", "2025-01-01T00:00:00Z", "other")],
    }
    first = sample_posts(None, own, peers, {})
    changed_own = [{**post, "body": "新增正文讲陶艺烧制温度", "detail_read": True} for post in own]
    changed_peers = deepcopy(peers)
    changed_peers["other"][0]["body"] = "AI 工具评测"
    second = sample_posts(None, changed_own, changed_peers, {})
    assert [(p["note_id"], p["source_id"]) for p in first] == [
        (p["note_id"], p["source_id"]) for p in second
    ]
    assert second[0]["detail_read"] is True


def test_returns_independent_full_copies_with_creator_names() -> None:
    own = [
        note(
            "own",
            "AI检索方法",
            None,
            body="完整正文",
            detail_read=True,
            tags=["AI"],
            content_type="video",
            extra={"nested": [1]},
        )
    ]
    before = deepcopy(own)
    result = sample_posts({"display_name": "示例作者"}, own, {}, {})
    assert result[0]["creator_name"] == "示例作者"
    for key, value in own[0].items():
        assert result[0][key] == value
    result[0]["tags"].append("changed")
    result[0]["extra"]["nested"].append(2)
    assert own == before


def test_weak_peer_is_available_when_no_topic_candidate_exists() -> None:
    own = [note("own", "古琴弦外之音", None)]
    peers = {"peer": [note("peer", "古琴演奏示范", "2025-01-01T00:00:00Z", "peer")]}
    result = sample_posts(None, own, peers, {"peer": {"display_name": "示例同行"}})
    assert result[1]["role"] == "peer"
    assert result[1]["creator_name"] == "示例同行"


def test_empty_and_invalid_strategy() -> None:
    assert sample_posts(None, [], {}, {}) == []
    with pytest.raises(ValueError, match="strategy"):
        sample_posts(None, [], {}, {}, "unsupported")


@pytest.mark.parametrize("strategy", ["recent", "representative"])
def test_only_recently_dated_peers_enter_samples_and_recent_works_take_priority(
    strategy: str,
) -> None:
    own = [note("own", "AI检索评估", "2025-01-01T00:00:00Z")]
    peers = {
        "active": [
            note("old", "AI与登山装备跨界", "2024-01-01T00:00:00Z", "active"),
            note("new", "AI检索流程", "2025-01-14T00:00:00Z", "active"),
            note("recent", "AI图片识别", "2025-01-12T00:00:00Z", "active"),
        ],
        "unknown": [note("undated", "AI检索评估", None, "unknown")],
        "stale": [note("stale", "AI检索评估", "2024-01-01T00:00:00Z", "stale")],
        "future": [note("future", "AI检索评估", "2025-01-16T00:00:00Z", "future")],
    }
    selected = sample_posts(None, own, peers, {}, strategy)
    assert [post["note_id"] for post in selected] == ["own", "new", "recent"]
    assert {post["creator_id"] for post in selected[1:]} == {"active"}


def test_frozen_history_is_preserved_while_five_recent_update_and_legacy_selection_expands() -> (
    None
):
    own = [note(f"tech{i}", "AI检索流程", f"2025-01-{10 - i:02}T00:00:00Z") for i in range(6)]
    own += [
        note("travel", "露营生活见闻", "2024-02-01T00:00:00Z"),
        note("food", "烘焙体验", "2024-01-01T00:00:00Z"),
    ]
    legacy = ["tech0", "tech1", "food"]
    expanded = select_own_posts(own, "representative", legacy)
    assert len(expanded) == 7
    assert [p["note_id"] for p in expanded[:5]] == [f"tech{i}" for i in range(5)]
    assert expanded[5]["note_id"] == "food"
    assert expanded[5]["sample_reason"] == "补充近期未覆盖的标题组代表"
    frozen = [p["note_id"] for p in expanded]
    new = note("new", "AI检索验证", "2025-01-11T00:00:00Z")
    richer = note("newer-food", "烘焙食谱", "2025-01-01T00:00:00Z")
    selected = select_own_posts([new, richer, *own], "representative", frozen)
    assert [p["note_id"] for p in selected[:5]] == ["new", "tech0", "tech1", "tech2", "tech3"]
    assert {p["note_id"] for p in selected[5:]} == {"food", "travel"}
    assert len(select_own_posts([new, *own], "recent", frozen)) == 5


def test_freezing_preserves_selection_reasons_and_overview_for_unchanged_works() -> None:
    own = [note(f"tech{i}", "AI检索流程", f"2025-01-{10 - i:02}T00:00:00Z") for i in range(5)]
    own += [note("travel", "露营见闻", "2024-01-01T00:00:00Z"), note("food", "烘焙体验", None)]
    first = select_own_posts(own, "representative")
    frozen = select_own_posts(own, "representative", [p["note_id"] for p in first])
    assert frozen == first
    assert title_overview(own, frozen) == title_overview(own, first)


def test_representatives_do_not_use_body_tags_or_popularity_and_are_independent_copies() -> None:
    own = [note(f"tech{i}", "AI检索流程", f"2025-01-{10 - i:02}T00:00:00Z") for i in range(5)]
    own += [
        note("travel", "露营生活见闻", "2024-02-01T00:00:00Z", extra={"nested": [1]}),
        note("food", "烘焙体验", "2024-01-01T00:00:00Z"),
    ]
    before = deepcopy(own)
    first = select_own_posts(own, "representative")
    richer = [
        {
            **p,
            "body": "正文讲完全不同的主题",
            "detail_read": True,
            "tags": ["无关标签"],
            "likes": 99999999,
        }
        for p in reversed(own)
    ]
    second = select_own_posts(richer, "representative")
    assert [(p["note_id"], p["title_group_id"], p["sample_reason"]) for p in first] == [
        (p["note_id"], p["title_group_id"], p["sample_reason"]) for p in second
    ]
    next(p for p in first if p["note_id"] == "travel")["extra"]["nested"].append(2)
    assert own == before


def test_title_groups_distinguish_diary_and_technical_expression_and_ignore_daily_template() -> (
    None
):
    own = [
        note("a", "20250102 算法的周一", "2025-01-02T00:00:00Z"),
        note("b", "20250101 算法评估方法", "2025-01-01T00:00:00Z"),
        note("c", "2024年3月2日 日记 漫长的告别", None),
        note("d", "20240301 每日记录 漫长的告别", None),
    ]
    result = select_own_posts(own, "representative")
    assert result[0]["title_group_id"] == "work"
    assert result[1]["title_group_id"] == "technology"
    assert result[2]["title_group_id"] == result[3]["title_group_id"]
    assert result[2]["published_at"] is None


def test_overview_is_bounded_discloses_omission_and_does_not_send_full_titles_or_bodies() -> None:
    own = [
        note(f"n{i}", f"独特词面{chr(0x4E30 + i)}" * 30, None, body="敏感正文不进入标题摘要")
        for i in range(20)
    ]
    selected = select_own_posts(own, "representative")
    overview = title_overview(own, selected)
    assert overview["observed_title_count"] == overview["total_post_count"] == 20
    assert overview["group_count"] == 20
    assert overview["shown_group_count"] == 12
    assert overview["omitted_group_count"] == 8
    assert overview["omitted_title_count"] == 8
    assert overview["truncated"]
    assert all(
        len(title) <= 80 for group in overview["groups"] for title in group["representative_titles"]
    )
    assert "敏感正文" not in str(overview)
    assert title_overview(list(reversed(own)), selected) == overview


def test_overview_reports_every_observed_title_but_only_two_examples_per_group() -> None:
    own = [note(str(i), f"AI检索验证{i}", f"2025-01-{i + 1:02}T00:00:00Z") for i in range(10)]
    selected = select_own_posts(own, "recent")
    overview = title_overview(own, selected)
    group = overview["groups"][0]
    assert group["count"] == 10 and group["selected_count"] == 5
    assert len(group["representative_titles"]) == 2
    assert overview["omitted_title_count"] == 8 and overview["truncated"]
    empty = title_overview([], [])
    assert empty["total_post_count"] == 0 and empty["groups"] == []
    assert empty["truncated"] is False


def test_overview_marks_omitted_empty_title_groups_as_truncated() -> None:
    own = [note(str(i), "", None) for i in range(20)]
    overview = title_overview(own, [])
    assert overview["observed_title_count"] == 0
    assert overview["total_post_count"] == 20
    assert overview["omitted_group_count"] == 8
    assert overview["truncated"] is True
