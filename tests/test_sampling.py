"""Synthetic sampling fixtures; no account data or server dependencies."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

import pytest

from rednote_creator import activity
from rednote_creator.sampling import sample_posts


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
        for i, word in enumerate(["素材", "检索", "分类", "写作"])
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
    assert len(result) == 7
    assert [post["source_id"] for post in result] == [f"S{i}" for i in range(1, 8)]
    assert [post["role"] for post in result] == ["own"] * 3 + ["peer"] * 4
    assert {post["creator_id"] for post in result[3:]} == {"a", "b"}
    assert result[0]["note_id"] == "own-3"


def test_recent_mode_orders_known_times_before_unknown() -> None:
    posts = [
        note("unknown", "旅行收纳清单", None),
        note("early", "算法工程实践", "2025-01-01T01:00:00+08:00"),
        note("new", "宠物摄影方法", "2025-01-01T00:00:00Z"),
        note("oldest", "厨房食谱整理", "2024-01-01T00:00:00Z"),
    ]
    result = sample_posts(None, posts, {}, {}, "recent")
    assert [post["note_id"] for post in result] == ["new", "early", "oldest"]


def test_representative_mode_includes_latest_and_time_content_diversity() -> None:
    posts = [
        note("new", "AI检索流程", "2025-04-04T00:00:00Z", tags=["AI"]),
        note("near", "AI问答结构", "2025-04-03T00:00:00Z", tags=["AI"]),
        note("nearer", "AI工具测评", "2025-04-02T00:00:00Z", tags=["AI"]),
        note("distant", "露营生活见闻", "2024-01-01T00:00:00Z", tags=["旅行"]),
    ]
    recent = sample_posts(None, posts, {}, {}, "recent")
    representative = sample_posts(None, posts, {}, {})
    assert recent[0]["note_id"] == representative[0]["note_id"] == "new"
    assert "distant" not in {post["note_id"] for post in recent}
    assert representative[1]["note_id"] == "near"
    assert representative[2]["note_id"] == "distant"


@pytest.mark.parametrize("strategy", ["recent", "representative"])
def test_latest_two_are_not_removed_by_daily_title_deduplication(strategy: str) -> None:
    posts = [
        note("new", "2025年4月3日 周四日记 推荐算法工程实践", "2025-04-03T00:00:00Z"),
        note("repeat", "20250402 每日记录 推荐算法工程实践", "2025-04-02T00:00:00Z"),
        note("different", "20250401 登山背包选购方法", "2025-04-01T00:00:00Z"),
    ]
    result = sample_posts(None, posts, {}, {}, strategy)
    assert [post["note_id"] for post in result] == ["new", "repeat", "different"]


def test_sparse_titles_and_shared_tags_do_not_establish_duplicates() -> None:
    posts = [note(str(i), "日记", f"2025-01-0{i + 1}T00:00:00Z", tags=["生活"]) for i in range(3)]
    assert len(sample_posts(None, posts, {}, {})) == 3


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
    own = [note("own", "AI检索评估", None)]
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
