"""Core positioning freshness uses its own dated evidence, independent of peer refreshes."""

from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from typing import TYPE_CHECKING, Any

import pytest

from rednote_creator.database import Database
from rednote_creator.positioning import (
    build_core_positioning,
    build_positioning_sources,
    build_publication,
)
from rednote_creator.research import PROMPT_VERSION
from rednote_creator.service import CreatorService

if TYPE_CHECKING:
    from pathlib import Path


def save_positioning_report(service: CreatorService, **changes: Any) -> dict[str, Any]:
    """Store an already-validated synthetic report without any model request."""
    owner, own, _, _ = service._data()
    assert owner is not None
    sample = [{**post, "role": "own", "source_id": f"S{i + 1}"} for i, post in enumerate(own[:7])]
    report = {
        "prompt_version": PROMPT_VERSION,
        "positioning": {
            "summary": "个人记录",
            "identity": "个人实践者",
            "readers": "关注经历的读者",
            "distinctive_value": "真实经历",
            "mainline": "记录选择与变化",
            "expression_style": "第一人称日记",
            "evidence": [],
        },
        "peer_search": [
            {
                "keyword": "工程师 个人日记",
                "reason": "对照个人经历的表达方式",
                "evidence": [{"source_id": "S1", "quote": "记录"}],
            }
        ],
        "positioning_sources": build_positioning_sources(sample),
        "publication": build_publication(sample),
        "generated_at": "2025-02-01T00:00:00+00:00",
        "model": "synthetic",
        "peers": [],
        **changes,
    }
    service.db.conn.execute(
        "CREATE TABLE IF NOT EXISTS research_jobs (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, "
        "fingerprint TEXT NOT NULL, status TEXT NOT NULL, data_json TEXT NOT NULL)"
    )
    job = {"status": "complete", "report": report}
    service.db.conn.execute(
        "INSERT INTO research_jobs VALUES(?,?,?,?,?)",
        (
            str(uuid.uuid4()),
            owner["creator_id"],
            "synthetic",
            "complete",
            json.dumps(job),
        ),
    )
    service.db.conn.commit()
    return report


@pytest.fixture
def positioned(tmp_path: Path) -> CreatorService:
    db = Database(tmp_path / "creator.db")
    db.initialize()
    service = CreatorService(db)
    service.setup({"creator_id": "owner"})
    service.ingest(
        {
            "posts": [
                {
                    "note_id": f"own{i}",
                    "creator_id": "owner",
                    "title": f"工作记录{i}",
                    "body": "记录一个真实的选择。",
                    "detail_read": True,
                    "published_at": f"2025-01-{i + 1:02}T00:00:00Z",
                }
                for i in range(5)
            ]
        }
    )
    save_positioning_report(service)
    return service


def test_publication_normalizes_dates_and_never_uses_observation_time() -> None:
    posts = [
        {"note_id": "a", "published_at": "2025-01-01T02:00:00+08:00", "role": "own"},
        {"note_id": "b", "published_at": None, "observed_at": "2030-01-01T00:00:00Z"},
        {"note_id": "peer", "published_at": "2026-01-01T00:00:00Z", "role": "peer"},
    ]
    result = build_publication(posts)
    assert result["post_count"] == 2 and result["known_date_count"] == 1
    assert result["unknown_date_count"] == 1
    assert result["latest_published_at"] == "2024-12-31T18:00:00+00:00"
    assert result["earliest_published_at"] == result["latest_published_at"]
    assert result["latest_note_ids"] == ["a"]


def test_current_core_uses_saved_publication_and_not_report_generation_date(
    positioned: CreatorService,
) -> None:
    result = build_core_positioning(positioned)
    assert result["status"] == result["discovery"]["status"] == "ready"
    assert result["generated_at"] == "2025-02-01T00:00:00+00:00"
    assert result["publication"]["latest_published_at"] == "2025-01-05T00:00:00+00:00"
    assert len(result["sources"]) == 5
    assert result["discovery"]["queries"][0]["keyword"] == "工程师 个人日记"


@pytest.mark.parametrize(
    "changed",
    [
        {"title": "修改了标题"},
        {"body": "记录正文变化", "detail_read": True},
        {"published_at": "2025-01-06T00:00:00Z"},
    ],
)
def test_own_evidence_changes_make_core_outdated(positioned: CreatorService, changed: dict) -> None:
    positioned.ingest({"posts": [{"note_id": "own0", "creator_id": "owner", **changed}]})
    result = build_core_positioning(positioned)
    assert result["status"] == "outdated" and result["positioning"]
    assert result["discovery"]["status"] == "waiting_positioning"
    assert result["discovery"]["queries"] == []


def test_new_recent_post_requires_refresh_but_older_title_and_peer_body_do_not(
    positioned: CreatorService,
) -> None:
    positioned.ingest(
        {
            "posts": [
                {
                    "note_id": "older",
                    "creator_id": "owner",
                    "title": "旧稿补入",
                    "published_at": "2020-01-01T00:00:00Z",
                },
                {
                    "note_id": "peer",
                    "creator_id": "peer",
                    "title": "同行记录",
                    "body": "新增同行正文",
                    "detail_read": True,
                },
            ]
        }
    )
    assert build_core_positioning(positioned)["status"] == "ready"
    positioned.ingest(
        {
            "posts": [
                {
                    "note_id": "new",
                    "creator_id": "owner",
                    "title": "新稿",
                    "published_at": "2025-01-06T00:00:00Z",
                }
            ]
        }
    )
    assert build_core_positioning(positioned)["status"] == "outdated"


def test_legacy_report_dates_remain_unknown_despite_current_known_dates(
    positioned: CreatorService,
) -> None:
    save_positioning_report(
        positioned,
        prompt_version="7",
        positioning_sources=None,
        publication=None,
        sources=[{"role": "own", "source_id": "S1", "title": "旧标题"}],
    )
    result = build_core_positioning(positioned)
    assert result["status"] == "outdated"
    assert result["publication"]["latest_published_at"] is None
    assert result["publication"]["unknown_date_count"] == 1
    assert result["sources"][0]["published_at"] is None


def test_latest_completed_report_and_current_owner_are_the_only_authority(
    positioned: CreatorService,
) -> None:
    save_positioning_report(positioned, prompt_version="7")
    assert build_core_positioning(positioned)["status"] == "outdated"
    positioned.setup({"creator_id": "another"})
    result = build_core_positioning(positioned)
    assert result["status"] == "missing" and result["positioning"] is None
    assert result["sources"] == []


def test_sources_hash_full_verified_body_and_core_does_not_mutate_stored_report(
    positioned: CreatorService,
) -> None:
    source = {
        "note_id": "a",
        "source_id": "S1",
        "title": "标题",
        "body": "甲" * 5000 + "乙",
        "detail_read": True,
    }
    first = build_positioning_sources([source])
    second = build_positioning_sources([{**source, "body": "甲" * 5000 + "丙"}])
    assert first[0]["body_hash"] != second[0]["body_hash"]
    report = save_positioning_report(positioned)
    expected = deepcopy(report)
    build_core_positioning(positioned)["positioning"]["summary"] = "外部修改"
    assert build_core_positioning(positioned)["positioning"] == expected["positioning"]


def test_service_state_keeps_account_core_and_report_in_one_read_snapshot(
    positioned: CreatorService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    second = CreatorService(Database(positioned.db.path))
    original = positioned._data
    switched = False

    def change_after_read() -> Any:
        nonlocal switched
        records = original()
        if not switched:
            switched = True
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(second.setup, {"creator_id": "other"}).result(timeout=5)
        return records

    monkeypatch.setattr(positioned, "_data", change_after_read)
    try:
        state = positioned.state()
        assert state["owner"]["creator_id"] == "owner"
        assert {post["creator_id"] for post in state["posts"]} == {"owner"}
        assert state["core_positioning"]["status"] == "ready"
        assert len(state["core_positioning"]["sources"]) == 5
        assert state["report"]["profile"]["post_count"] == 5
        assert state["report"]["latest_post"]["creator_id"] == "owner"
        assert positioned.owner()["creator_id"] == "other"
    finally:
        second.db.close()


def test_service_state_reuses_an_existing_transaction(positioned: CreatorService) -> None:
    positioned.db.conn.execute("BEGIN")
    try:
        assert positioned.state()["core_positioning"]["status"] == "ready"
        assert positioned.db.conn.in_transaction
    finally:
        positioned.db.conn.rollback()
