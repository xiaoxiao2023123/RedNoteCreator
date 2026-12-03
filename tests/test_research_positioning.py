"""First positioning and full-body cache identity across the research workflow."""

from __future__ import annotations

from typing import Any

import pytest
from test_research import fill_bodies, valid_report, wait_job
from test_research import research as research

from rednote_creator.llm import ModelClient
from rednote_creator.research import ResearchService


def read_own_only(research: ResearchService) -> None:
    own = research.creator._data()[1]
    research.creator.ingest(
        {"posts": [{**post, "body": "记录自己的具体实践。", "detail_read": True} for post in own]}
    )


def test_first_core_is_not_blocked_by_unread_historical_peers(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read_own_only(research)
    state = research.state()
    assert state["core_positioning"]["status"] == "missing"
    assert state["ready"] is True
    assert state["coverage"]["peer_creators"] == 0
    research.include_active_peers()
    assert research.prepare()["queued"] == 0
    assert (
        research.db.conn.execute("SELECT count(*) FROM xhs_tasks WHERE type='detail'").fetchone()[0]
        == 0
    )
    monkeypatch.setattr(
        ModelClient,
        "generate",
        lambda self, prompt, pack: (
            valid_report(pack["posts"]),
            {},
        ),
    )
    assert wait_job(research, research.start()["id"])["status"] == "complete"
    assert research.state()["core_positioning"]["status"] == "ready"
    research.include_active_peers()
    assert research.prepare()["queued"] == 2
    assert research.state()["coverage"]["peer_creators"] == 1


def test_first_core_can_keep_already_read_peer_but_never_fetches_unread_sibling(
    research: ResearchService,
) -> None:
    read_own_only(research)
    peer = next(
        post for post in research.creator._rows("creator_posts") if post["creator_id"] == "peer"
    )
    research.creator.ingest(
        {"posts": [{**peer, "body": "展示一个实作过程。", "detail_read": True}]}
    )
    research.include_active_peers()
    state = research.state()
    assert state["ready"] is True
    assert state["coverage"]["peer_posts"] == state["coverage"]["peer_bodies"] == 1
    assert research.prepare()["queued"] == 0


def test_full_body_tail_change_invalidates_local_cache_without_increasing_model_text(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    original = next(post for post in research.creator._data()[1] if post["note_id"] == "own0")
    research.creator.ingest(
        {"posts": [{**original, "body": "甲" * 5000 + "乙", "detail_read": True}]}
    )
    calls: list[dict[str, Any]] = []

    def generate(_: ModelClient, prompt: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        calls.append(pack)
        # Synthetic valid quotes remain short even when the supplied work is long.
        quoted = [{**post, "body": post["body"][:60]} for post in pack["posts"]]
        return valid_report(quoted), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    first = wait_job(research, research.start()["id"])
    assert first["status"] == "complete"
    assert not research.state()["job"]["stale"]
    research.creator.ingest(
        {"posts": [{**original, "body": "甲" * 5000 + "丙", "detail_read": True}]}
    )
    state = research.state()
    assert state["core_positioning"]["status"] == "outdated"
    assert state["job"]["stale"] is True
    second = wait_job(research, research.start()["id"])
    assert second["status"] == "complete" and second["id"] != first["id"]
    assert research.state()["core_positioning"]["status"] == "ready"
    assert len(calls) == 2
    for pack in calls:
        supplied = next(post for post in pack["posts"] if post["note_id"] == "own0")
        assert supplied["body"] == "甲" * 5000
        assert supplied["body_truncated"] is True
        assert "own_body_hashes" not in pack


def test_preparing_outdated_positioning_never_collects_new_unread_peers(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    monkeypatch.setattr(
        ModelClient,
        "generate",
        lambda self, prompt, pack: (
            valid_report(pack["posts"]),
            {},
        ),
    )
    assert wait_job(research, research.start()["id"])["status"] == "complete"
    research.creator.ingest(
        {
            "posts": [
                {
                    "note_id": "own0",
                    "creator_id": "owner",
                    "body": "记录修改后的实践。",
                    "detail_read": True,
                },
                {
                    "note_id": "unread-peer",
                    "creator_id": "new-peer",
                    "title": "AI检索过程",
                    "url": "https://www.xiaohongshu.com/explore/unread-peer",
                    "published_at": "2025-01-14T00:00:00Z",
                },
            ]
        }
    )
    assert research.state()["core_positioning"]["status"] == "outdated"
    research.include_active_peers()
    assert "unread-peer" not in {post["note_id"] for post in research.sample()}
    assert research.prepare()["queued"] == 0
