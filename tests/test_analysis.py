"""Synthetic regressions for mixed-language evidence and content-led audience needs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from rednote_creator.activity import peer_activity
from rednote_creator.analysis import (
    TOPICS,
    audience,
    compare_peers,
    expected_audience,
    labels,
    profile,
)


@pytest.mark.parametrize(
    "text",
    [
        "这个AI工具可以整理清单",
        "Agent整理发票的过程",
        "多轮LLM问答实验",
        "AGENTS协作的结果",
        "评估llms的回答",
        "评估aGeNt：整理发票",
    ],
)
def test_english_terms_match_case_insensitively_next_to_chinese(text: str) -> None:
    assert "AI与智能体" in labels(text, TOPICS)


@pytest.mark.parametrize(
    "text", ["email maintenance", "reagent chemistry", "aim", "agent_name", "agent007"]
)
def test_short_terms_do_not_match_inside_english_words(text: str) -> None:
    assert "AI与智能体" not in labels(text, TOPICS)


def test_historical_topic_counts_include_mixed_language_titles() -> None:
    portrait = profile(
        [
            {"note_id": "synthetic-a", "title": "Agent整理发票的过程"},
            {"note_id": "synthetic-b", "title": "业务流程里Agent的检索表现"},
            {"note_id": "synthetic-c", "title": "LLM多轮问答的边界"},
        ]
    )
    topic = next(item for item in portrait["topics"] if item["label"] == "AI与智能体")
    assert topic["count"] == 3
    assert len(topic["evidence"]) == 3


def test_content_needs_outrank_unrelated_tags_and_inline_hashtags() -> None:
    post = {
        "note_id": "synthetic-life",
        "title": "离职之后的春天",
        "body": "我想养猫，也想安排徒步旅行。 #AI[话题]# #算法 #LLM",
        "url": "https://www.xiaohongshu.com/explore/synthetic-life",
        "tags": ["算法", "LLM", "程序员", "AI", "Python", "软件", "美妆", "论文", "工具", "生活"],
    }
    result = expected_audience(post)
    assert [item["topic"] for item in result] == ["职场与成长", "宠物", "旅行与户外"]
    assert result[0]["label"] == "正在思考工作与个人生活如何安排的人"
    assert all(item["source"] == "title_body" for item in result)
    assert all(item["evidence"][0]["note_id"] == post["note_id"] for item in result)
    assert "标题出现「离职」" in result[0]["reason"]
    assert "正文出现「养猫」" in result[1]["reason"]
    assert all("程序员" not in item["label"] and "对「" not in item["label"] for item in result)


def test_evaluation_content_describes_a_need_not_a_demographic() -> None:
    result = expected_audience(
        {"note_id": "synthetic-eval", "title": "Agent检索对比", "body": "实测两个版本的检索结果"}
    )
    assert result[0]["label"] == "想比较智能体或大模型方案的实际效果与适用边界的人"
    assert "尚未由受众数据验证" in result[0]["basis"]


def test_tags_alone_produce_at_most_two_explicit_weak_hypotheses() -> None:
    result = expected_audience(
        {"title": "一页备忘", "tags": ["旅行", "LLM", "算法", "宠物", "美妆"]}
    )
    assert len(result) == 2
    assert result[0]["topic"] == "旅行与户外"
    assert all(item["source"] == "tags" for item in result)
    assert all("弱线索" in item["basis"] and "仅标签" in item["reason"] for item in result)


def test_content_hypotheses_are_capped_and_unknown_needs_not_invented() -> None:
    assert (
        len(expected_audience({"body": "AI 工具 编程 论文 职场 美食 旅行 宠物 摄影 运动 穿搭"}))
        == 5
    )
    assert expected_audience({"title": "弦外之音", "tags": ["古琴"]}) == []
    assert expected_audience({}) == []


def test_content_hypotheses_never_create_observed_audience() -> None:
    post = {"note_id": "synthetic-post", "title": "养猫的日常", "body": "记录猫咪的变化"}
    result = audience(post, [], [post])
    assert result["expected"]
    assert result["observed"]["unique_actors"] == 0
    assert result["observed"]["actors"] == []
    assert any("规则未命中" in value for value in result["limitations"])


def test_topic_backed_peer_precedes_higher_scoring_single_title_match() -> None:
    own = profile([{"note_id": "own", "title": "AI清单评测"}])
    peers = {
        "weak": [{"note_id": "weak-note", "title": "清单评测"}],
        "topic": [{"note_id": "topic-note", "title": "AI 论文 职场 旅行 工具 摄影 实测"}],
    }
    result = compare_peers(own, peers, {})
    assert [item["creator_id"] for item in result] == ["topic", "weak"]
    assert result[1]["similarity"] > result[0]["similarity"]
    assert result[0]["shared_topics"] == ["AI与智能体"]
    assert result[1]["match_basis"] == "weak_title_overlap"


def test_activity_window_uses_only_real_aware_publication_times() -> None:
    now = datetime(2025, 2, 1, tzinfo=UTC)
    for value in (now, now - timedelta(days=30)):
        result = peer_activity([{"published_at": value.isoformat()}], now=now)
        assert result["activity"] == "active"
        assert result["recent_post_count"] == 1
        assert result["last_published_at"] == value.isoformat()
    for value in (None, "invalid", "2025-01-31T00:00:00", "2025-02-02T00:00:00Z"):
        result = peer_activity([{"published_at": value, "collected_at": now.isoformat()}], now=now)
        assert result["activity"] == "unknown"
        assert result["last_published_at"] is None
    result = peer_activity(
        [{"published_at": (now - timedelta(days=30, seconds=1)).isoformat()}], now=now,
    )
    assert result["activity"] == "no_recent_evidence"
    assert "不代表账号" in result["activity_note"]


def test_peer_comparison_exposes_activity_and_does_not_hide_unknown_dates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rednote_creator import activity

    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 2, 1, tzinfo=UTC))
    result = compare_peers(
        profile([{"note_id": "own", "title": "AI检索"}]),
        {
            "unknown": [{"note_id": "unknown", "title": "AI检索"}],
            "recent": [{"note_id": "recent", "title": "AI检索",
                        "published_at": "2025-01-31T08:00:00+08:00"}],
            "old": [{"note_id": "old", "title": "AI检索",
                     "published_at": "2024-01-01T00:00:00Z"}],
        }, {},
    )
    assert result[0]["creator_id"] == "recent"
    assert result[0]["last_published_at"] == "2025-01-31T00:00:00+00:00"
    assert {peer["creator_id"]: peer["activity"] for peer in result} == {
        "recent": "active", "unknown": "unknown", "old": "no_recent_evidence",
    }


def test_peer_search_combines_topic_and_personal_form_without_tag_pollution() -> None:
    from rednote_creator.analysis import discovery_keywords, post_topics

    posts = [
        {"note_id": "a", "title": "我的算法工作日常", "body": "今天复盘推荐系统实验。"},
        {"note_id": "b", "title": "工作记录", "body": "我还在调整算法，记录过程。"},
    ]
    queries = discovery_keywords(posts)
    assert len(queries) <= 3
    assert queries[0].endswith(" 工作日常")
    assert any(" " not in query for query in queries), "retain a broad recall query"
    life = {"title": "养猫生活", "body": "记录小猫。 #AI[话题]# #LLM", "tags": ["AI", "LLM"]}
    assert "AI与智能体" not in post_topics(life)
    assert all("ai" not in query.lower() and "llm" not in query.lower()
               for query in discovery_keywords([life]))


def test_peer_search_technical_content_stays_technical_and_unknown_uses_title() -> None:
    from rednote_creator.analysis import discovery_keywords

    assert discovery_keywords([]) == []
    queries = discovery_keywords([{"title": "AI评测论文", "body": "实验结果与对比"}])
    assert all("日常" not in query for query in queries)
    assert discovery_keywords([{"title": "古琴弦外之音"}]) == ["古琴弦外之音"]
