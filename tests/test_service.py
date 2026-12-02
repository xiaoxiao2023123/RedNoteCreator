"""Creator conclusions are traceable to works and visible interactions."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rednote_creator.api import create_router
from rednote_creator.database import Database
from rednote_creator.llm import SettingsStore
from rednote_creator.research import ResearchService
from rednote_creator.service import CreatorService

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def service(tmp_path: Path) -> CreatorService:
    db = Database(tmp_path / "creator.db")
    db.initialize()
    return CreatorService(db)


def post(note_id: str, creator_id: str = "owner", **values: Any) -> dict[str, Any]:
    return {
        "note_id": note_id,
        "creator_id": creator_id,
        "title": "AI 工具入门教程",
        "url": f"https://www.xiaohongshu.com/explore/{note_id}",
        "published_at": "2025-01-01T00:00:00Z",
        **values,
    }


def setup(service: CreatorService) -> None:
    service.setup({"creator_id": "owner", "display_name": "测试博主"})


def test_empty_workspace_has_no_invented_profile(service: CreatorService) -> None:
    report = service.report()
    assert report["profile"]["topics"] == []
    assert report["peers"] == []
    assert report["latest_post"] is None
    assert report["audience"]["expected"] == []
    assert service.discover()["status"] == "needs_owner"


def test_pipeline_profiles_peers_drafts_and_observed_audience(service: CreatorService) -> None:
    setup(service)
    service.ingest(
        {
            "posts": [
                post("old"),
                post("latest", published_at="2025-02-01T00:00:00Z"),
                post("peer1", "peer", title="AI 工具实测对比", body="版本1 环境测试"),
                post("unrelated", "other", title="今天海边旅行攻略"),
            ],
            "interactions": [
                {"note_id": "old", "actor_id": "a", "kind": "like"},
                {
                    "note_id": "latest",
                    "actor_id": "a",
                    "kind": "comment",
                    "text": "怎么复现？给个代码链接",
                    "occurred_at": "2025-02-01T10:00:00Z",
                    "actor_bio": "公开自述",
                },
                {"note_id": "latest", "actor_id": "b", "kind": "like"},
                {"note_id": "peer1", "actor_id": "outsider", "kind": "like"},
            ],
        }
    )
    report = service.report()
    assert report["profile"]["post_count"] == 2
    assert [peer["creator_id"] for peer in report["peers"]] == ["peer"]
    assert report["latest_post"]["note_id"] == "latest"
    observed = report["audience"]["observed"]
    assert observed["unique_actors"] == 2
    assert observed["repeat_actors"] == 1
    assert observed["hours"] == [{"hour": 18, "count": 1}]
    assert observed["unknown_time_count"] == 1
    assert observed["needs"][0]["label"] == "步骤与复现"
    assert report["audience"]["expected"][0]["basis"].startswith("根据稿件主题推测")
    draft = service.draft("AI 工具实测教程", "对比各种工具效果")
    assert draft["references"]
    assert draft["peer_references"][0]["creator_id"] == "peer"
    assert any(s["title"] == "说明实测条件" for s in draft["suggestions"])


def test_sparse_reingest_preserves_details_and_deduplicates_interactions(
    service: CreatorService,
) -> None:
    setup(service)
    full = post("one", body="第一步 操作与结果", like_count=8)
    event = {"note_id": "one", "actor_id": "viewer", "kind": "like"}
    service.ingest({"posts": [full], "interactions": [event]})
    result = service.ingest(
        {"posts": [post("one", body="", published_at=None, like_count=0)], "interactions": [event]}
    )
    assert result["interactions"] == 0
    stored = service.state()["posts"][0]
    assert stored["body"] == full["body"]
    assert stored["published_at"] is not None
    assert stored["like_count"] == 0


def test_unknown_publication_time_never_becomes_latest(service: CreatorService) -> None:
    setup(service)
    service.ingest({"posts": [post("dated"), post("unknown", published_at=None)]})
    assert service.report()["latest_post"]["note_id"] == "dated"
    assert service.state()["coverage"]["unknown_publication_time"] == 1
    assert any("可能并非" in limit for limit in service.report()["limitations"])


def test_same_name_never_merges_authors_or_switches_owner(service: CreatorService) -> None:
    setup(service)
    service.ingest(
        {
            "profile": {"creator_id": "peer", "display_name": "测试博主", "is_self": True},
            "posts": [post("one"), post("two", "peer")],
        }
    )
    assert service.owner()["creator_id"] == "owner"
    assert service.report()["profile"]["post_count"] == 1
    with pytest.raises(ValueError, match="作者 ID"):
        service.ingest({"posts": [post("third"), post("one", "imposter")]})
    assert service.report()["profile"]["post_count"] == 1  # rolled back whole batch


def test_discovery_is_bounded_deduplicated_and_owner_tagged(service: CreatorService) -> None:
    setup(service)
    assert service.discover()["queued"] == 0
    for index, title in enumerate(["AI 算法教程", "职场工作流工具", "旅行生活", "宠物美食"]):
        service.ingest({"posts": [post(f"own{index}", title=title)]})
    tasks = service.db.conn.execute("SELECT type,payload_json FROM xhs_tasks").fetchall()
    assert sum(row["type"] == "search" for row in tasks) <= 3
    assert len(tasks) <= 4
    assert all(json.loads(row["payload_json"])["creator_studio"] for row in tasks)
    assert all(json.loads(row["payload_json"])["creator_owner_id"] == "owner" for row in tasks)


def test_unknown_vocabulary_uses_title_search_fallback(service: CreatorService) -> None:
    setup(service)
    service.ingest({"posts": [post("one", title="古琴弦外之音")]})
    rows = service.db.conn.execute(
        "SELECT payload_json FROM xhs_tasks WHERE type='search'"
    ).fetchall()
    assert json.loads(rows[0][0])["keyword"] == "古琴弦外之音"


def test_discovered_cards_need_author_id_and_invalid_urls_are_rejected(
    service: CreatorService,
) -> None:
    setup(service)
    result = service.ingest_discovered_notes(
        [
            {
                "url": "https://www.xiaohongshu.com/explore/n1",
                "author": "display name",
                "title": "AI",
            },
            {"url": "https://www.xiaohongshu.com/explore/n2", "author_id": "owner", "title": "AI"},
        ]
    )
    assert result["skipped"] == 1
    assert service.report()["profile"]["post_count"] == 1
    with pytest.raises(ValidationError):
        service.ingest({"posts": [post("bad", url="javascript:alert(1)")]})
    with pytest.raises(ValidationError):
        service.ingest({"posts": [post("bad", published_at="2025-01-01T00:00:00")]})


def test_style_affects_relevance_and_learning_evidence_is_exact(service: CreatorService) -> None:
    setup(service)
    service.ingest(
        {
            "posts": [
                post("own", title="AI 教程"),
                post("similar", "same-style", title="AI 入门步骤"),
                post("different", "different-style", title="AI 实测评测", like_count=999999),
            ]
        }
    )
    peers = service.report()["peers"]
    assert peers[0]["creator_id"] == "same-style"
    assert peers[0]["shared_styles"] == ["步骤教学"]
    other = peers[1]
    assert any("AI 实测评测" in point for point in other["learning_points"])
    assert any(ref["note_id"] == "different" for ref in other["evidence"])


def test_api_validation_and_database_restart(service: CreatorService, tmp_path: Path) -> None:
    app = FastAPI()
    research = ResearchService(service, SettingsStore(tmp_path / "model.json"))
    app.include_router(create_router(service, research))
    client = TestClient(app)
    assert client.post("/api/creator/setup", json={"creator_id": "owner"}).status_code == 200
    assert client.post("/api/creator/ingest", json={"posts": [post("n1")]}).status_code == 200
    assert client.post("/api/creator/draft", json={}).status_code == 422
    assert (
        client.post("/api/creator/ingest", json={"posts": [post("bad", like_count=-1)]}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/creator/setup",
            json={"creator_id": "owner", "profile_url": "https://evil.example/owner"},
        ).status_code
        == 422
    )
    assert CreatorService(service.db).report()["profile"]["post_count"] == 1
    assert client.get("/api/creator/report").json()["profile"]["topics"]
    research.close()


def test_later_public_actor_profile_enriches_observation_without_demographic_inference(
    service: CreatorService,
) -> None:
    setup(service)
    service.ingest(
        {
            "posts": [post("one")],
            "interactions": [{"note_id": "one", "actor_id": "actor", "kind": "like"}],
        }
    )
    service.ingest(
        {
            "profile": {
                "creator_id": "actor",
                "display_name": "公开昵称",
                "bio": "我正在学习使用新工具",
                "is_self": False,
            }
        }
    )
    actor = service.report()["audience"]["observed"]["actors"][0]
    assert actor["display_name"] == "公开昵称"
    assert actor["self_description"] == "我正在学习使用新工具"
    assert "occupation" not in actor


def test_explicit_goal_can_be_cleared_without_erasing_public_bio(service: CreatorService) -> None:
    service.setup({"creator_id": "owner", "goal": "更深入的教程", "bio": "公开介绍"})
    service.setup({"creator_id": "owner", "goal": ""})
    assert service.owner()["goal"] == ""
    assert service.owner()["bio"] == "公开介绍"


def test_failed_jobs_only_retry_explicitly_and_keep_terminal_history(
    service: CreatorService,
) -> None:
    setup(service)
    old_id = service.state()["tasks"][0]["id"]
    service.db.conn.execute("UPDATE xhs_tasks SET status='failed' WHERE id=?", (old_id,))
    service.db.conn.commit()
    assert service.discover()["queued"] == 0
    assert service.discover()["status"] == "needs_retry"
    result = service.discover(retry_failed=True)
    assert result["queued"] == 1
    assert result["task_ids"][0] != old_id
    assert (
        service.db.conn.execute("SELECT status FROM xhs_tasks WHERE id=?", (old_id,)).fetchone()[0]
        == "failed"
    )
    assert service.discover(retry_failed=True)["queued"] == 0


def test_explicit_retry_still_obeys_global_daily_budget(service: CreatorService) -> None:
    setup(service)
    for _ in range(25):
        service.db.conn.execute("UPDATE xhs_tasks SET status='failed'")
        service.db.conn.commit()
        result = service.discover(retry_failed=True)
    assert service.db.conn.execute("SELECT COUNT(*) FROM xhs_tasks").fetchone()[0] == 20
    assert result["status"] == "budget_exhausted"


def test_concurrent_discovery_is_atomic_across_service_instances(service: CreatorService) -> None:
    setup(service)
    second = CreatorService(service.db)
    service.db.conn.execute("DELETE FROM creator_collection")
    service.db.conn.execute("DELETE FROM xhs_tasks")
    service.db.conn.commit()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda index: (service if index % 2 else second).discover(), range(8))
        )
    assert sum(result["queued"] for result in results) == 1
    assert service.db.conn.execute("SELECT COUNT(*) FROM xhs_tasks").fetchone()[0] == 1


def test_unknown_topic_peers_have_explicitly_weak_text_evidence(service: CreatorService) -> None:
    setup(service)
    service.ingest(
        {"posts": [post("one", title="古琴弦外之音"), post("two", "peer", title="古琴演奏示范")]}
    )
    peer = service.report()["peers"][0]
    assert peer["match_basis"] == "weak_title_overlap"
    assert peer["shared_topics"] == []
    assert "古琴" in peer["shared_text_tokens"]
    assert "弱文本线索" in peer["learning_points"][0]
    assert service.draft("古琴指法", "演奏介绍")["peer_references"]


def test_state_orders_timezones_and_isolates_owner_tasks(service: CreatorService) -> None:
    setup(service)
    service.ingest(
        {
            "posts": [
                post("later", published_at="2025-01-01T00:00:00Z"),
                post("earlier", published_at="2025-01-01T01:00:00+08:00"),
            ]
        }
    )
    assert [item["note_id"] for item in service.state()["posts"]] == ["later", "earlier"]
    previous = {item["id"] for item in service.state()["tasks"]}
    service.setup({"creator_id": "new-owner"})
    assert not previous.intersection(item["id"] for item in service.state()["tasks"])


def test_enrichment_keeps_full_body_and_fills_unknown_event_time(service: CreatorService) -> None:
    setup(service)
    event = {
        "event_id": "visible-comment",
        "note_id": "one",
        "actor_id": "actor",
        "kind": "comment",
    }
    service.ingest(
        {
            "posts": [post("one", body="这是已经采集到的完整正文和所有操作步骤")],
            "interactions": [event],
        }
    )
    service.ingest(
        {
            "posts": [post("one", body="摘要")],
            "interactions": [
                {**event, "occurred_at": "2025-02-01T10:00:00Z", "actor_bio": "公开自述"}
            ],
        }
    )
    assert service.state()["posts"][0]["body"] == "这是已经采集到的完整正文和所有操作步骤"
    observed = service.report()["audience"]["observed"]
    assert observed["unknown_time_count"] == 0
    assert observed["interaction_count"] == 1
    assert observed["hours"] == [{"hour": 18, "count": 1}]
    with pytest.raises(ValueError, match="行为类型不可变更"):
        service.ingest({"interactions": [{**event, "actor_id": "another-person"}]})


def test_learning_guidance_prefers_topic_evidence_over_weak_title_overlap(
    service: CreatorService,
) -> None:
    setup(service)
    service.ingest(
        {
            "posts": [
                post("own", title="AI清单评测"),
                post("weak-note", "weak", title="清单评测"),
                post("topic-note", "topic", title="AI 论文 职场 旅行 工具 摄影 实测"),
            ]
        }
    )
    report = service.report()
    learning = next(
        item
        for item in report["guidance"]
        if item["title"] == "选择一个有共同线索的作品进行结构对照"
    )
    assert report["peers"][0]["creator_id"] == "topic"
    assert learning["evidence"][0]["note_id"] == "topic-note"
    assert service.draft("AI清单评测", "实测结果")["peer_references"][0]["creator_id"] == "topic"


@pytest.mark.parametrize("previous_detail_read", [False, True])
@pytest.mark.parametrize("detail_body", ["", "短正文"])
def test_real_detail_replaces_previous_text_even_when_shorter_or_empty(
    service: CreatorService, previous_detail_read: bool, detail_body: str,
) -> None:
    setup(service)
    service.ingest({"posts": [post(
        "one", body="先前较长的卡片摘要或已经过时的正文内容",
        detail_read=previous_detail_read,
    )]})
    service.ingest({"posts": [post("one", body=detail_body, detail_read=True)]})

    stored = service.state()["posts"][0]
    assert stored["detail_read"] is True
    assert stored["body"] == detail_body


@pytest.mark.parametrize("detail_body", ["", "真正的详情正文"])
def test_feed_card_cannot_replace_or_fill_a_confirmed_detail_body(
    service: CreatorService, detail_body: str,
) -> None:
    setup(service)
    service.ingest({"posts": [post("one", body=detail_body, detail_read=True)]})
    service.ingest({"posts": [post(
        "one", body="列表里显示的另一段更长摘要，不应冒充已经读到的正文",
        detail_read=False, like_count=9,
    )]})

    stored = service.state()["posts"][0]
    assert stored["detail_read"] is True
    assert stored["body"] == detail_body
    assert stored["like_count"] == 9
