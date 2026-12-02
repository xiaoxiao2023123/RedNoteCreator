"""Mocked research workflow and evidence validation using synthetic notes only."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from rednote_creator import activity
from rednote_creator.database import Database
from rednote_creator.llm import ModelClient, ModelError, ModelSettings, SettingsStore
from rednote_creator.research import ResearchBusy, ResearchService
from rednote_creator.research_schema import latest_source_id, validate_report
from rednote_creator.service import CreatorService


def valid_report(posts: list[dict[str, Any]]) -> dict[str, Any]:
    own = [post for post in posts if post["role"] == "own"]
    peers = {post["creator_id"]: post for post in posts if post["role"] == "peer"}
    latest = next(post for post in own if post["source_id"] == latest_source_id(posts))

    def action(post: dict[str, Any]) -> dict[str, Any]:
        return {
            "action": "补充一个可验证例子",
            "reason": "让读者能复现操作",
            "evidence": [{"source_id": post["source_id"], "quote": post["title"]}],
        }

    return {
        "positioning": {"summary": "围绕工具实践展开", "evidence": action(own[0])["evidence"]},
        "own_content": [
            {
                "source_id": post["source_id"],
                "main_point": "介绍一种操作方法",
                "structure": "问题到步骤",
                "strength": "步骤清楚",
                "weakness": "缺少边界",
            }
            for post in own
        ],
        "peers": [
            {
                "creator_id": creator_id,
                "summary": "提供操作示范",
                "similarities": ["讨论工具实践"],
                "differences": ["示范不同流程"],
                "learn": [action(post)],
                "sources": "未披露，未知",
            }
            for creator_id, post in peers.items()
        ],
        "latest": {
            "source_id": latest["source_id"],
            "diagnosis": "可以补充结果验证",
            "changes": [action(latest)],
            "title_options": ["怎样验证输出", "一次流程实验"],
            "opening": "从遇到的问题开始",
            "outline": ["问题", "验证步骤"],
            "closing": "邀请读者分享遇到的问题",
            "audience": [
                {
                    "segment": "希望复现操作的人",
                    "reason": "稿件给出操作流程",
                    "validation": "观察评论中的复现问题",
                }
            ],
            "experiment": "发布一个复现实例",
        },
        "limitations": ["仅基于所选文本样本"],
    }


@pytest.fixture
def research(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ResearchService]:
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 1, 15, tzinfo=UTC))
    db = Database(tmp_path / "creator.db")
    db.initialize()
    creator = CreatorService(db)
    creator.setup({"creator_id": "owner", "goal": "提高步骤清晰度"})
    posts = []
    for index, title in enumerate(["AI检索过程", "AI写作工具", "AI分类流程"]):
        posts.append(
            {
                "note_id": f"own{index}",
                "creator_id": "owner",
                "title": title,
                "published_at": f"2025-01-0{index + 1}T00:00:00Z",
                "url": f"https://www.xiaohongshu.com/explore/own{index}?xsec_token=synthetic-token",
            }
        )
    posts.extend(
        {
            "note_id": f"peer{index}",
            "creator_id": "peer",
            "title": title,
            "published_at": "2025-01-04T00:00:00Z",
            "url": f"https://www.xiaohongshu.com/explore/peer{index}",
        }
        for index, title in enumerate(["AI检索示范", "AI词典工具"])
    )
    creator.ingest({"posts": posts})
    store = SettingsStore(tmp_path / "model.json")
    store.save(
        ModelSettings(provider="ollama", base_url="http://127.0.0.1:11434/v1", model="synthetic")
    )
    service = ResearchService(creator, store)
    try:
        yield service
    finally:
        service.close()
        db.close()


def fill_bodies(research: ResearchService) -> None:
    posts = research.creator._rows("creator_posts")
    research.creator.ingest(
        {
            "posts": [
                {**post, "body": "先运行一步，再验证输出结果。", "detail_read": True}
                for post in posts
            ]
        }
    )


def wait_job(research: ResearchService, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        row = research.db.conn.execute(
            "SELECT data_json FROM research_jobs WHERE id=?", (job_id,)
        ).fetchone()
        job = json.loads(row[0])
        if job["status"] != "running":
            return job
        time.sleep(0.005)
    raise AssertionError("mock research did not finish")


def test_valid_schema_requires_exact_quotes_source_ids_and_authors(
    research: ResearchService,
) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    report = valid_report(posts)
    assert validate_report(report, posts)["latest"]["source_id"] == posts[0]["source_id"]
    own = next(post for post in posts if post["role"] == "own")
    peer = next(post for post in posts if post["role"] == "peer")
    invalid = []
    item = deepcopy(report)
    item["positioning"]["evidence"][0]["source_id"] = "S999"
    invalid.append(item)
    item = deepcopy(report)
    item["positioning"]["evidence"][0]["quote"] = "这句话从未出现在样本中"
    invalid.append(item)
    item = deepcopy(report)
    item["positioning"]["evidence"] = [{"source_id": peer["source_id"], "quote": peer["title"]}]
    invalid.append(item)
    item = deepcopy(report)
    item["peers"][0]["learn"][0]["evidence"] = [
        {"source_id": own["source_id"], "quote": own["title"]}
    ]
    invalid.append(item)
    item = deepcopy(report)
    item["peers"][0]["creator_id"] = "invented-author"
    invalid.append(item)
    item = deepcopy(report)
    item["latest"]["source_id"] = peer["source_id"]
    invalid.append(item)
    item = deepcopy(report)
    item["own_content"][1] = deepcopy(item["own_content"][0])
    invalid.append(item)
    item = deepcopy(report)
    item["positioning"]["url"] = "https://invented.example"
    invalid.append(item)
    for changed in invalid:
        with pytest.raises(ValueError):
            validate_report(changed, posts)


def test_prepare_is_idempotent_skips_read_notes_and_uses_only_selected_details(
    research: ResearchService,
) -> None:
    sample = research.sample()
    research.creator.ingest(
        {
            "posts": [
                {**sample[0], "body": "已提供完整说明", "detail_read": True},
                {**sample[-1], "detail_read": True},
            ]
        }
    )
    result = research.prepare()
    assert result["queued"] == len(sample) - 2
    assert research.prepare()["queued"] == 0
    rows = research.db.conn.execute(
        "SELECT payload_json FROM xhs_tasks WHERE type='detail'"
    ).fetchall()
    expected = {post["note_id"] for post in sample[1:-1]}
    assert {json.loads(row[0])["note_id"] for row in rows} == expected
    assert all(json.loads(row[0])["creator_owner_id"] == "owner" for row in rows)
    assert research.state()["ready"] is False


@pytest.mark.parametrize("include_detail_flag", [False, True])
def test_card_summaries_are_not_verified_bodies_and_all_need_detail_reads(
    research: ResearchService, include_detail_flag: bool,
) -> None:
    sample = research.sample()
    posts = []
    for post in sample:
        item = {**post, "body": "仅卡片摘要"}
        item.pop("detail_read", None)
        if include_detail_flag:
            item["detail_read"] = False
        posts.append(item)
    research.creator.ingest({"posts": posts})

    state = research.state()
    assert state["ready"] is False
    assert state["coverage"]["own_bodies"] == 0
    assert state["coverage"]["peer_bodies"] == 0
    assert all(not post["has_body"] for post in state["sample"])
    pack = research.pack(research.sample())
    assert all(post["body"] == "" for post in pack["posts"])
    assert "仅卡片摘要" not in json.dumps(pack, ensure_ascii=False)

    assert research.prepare()["queued"] == len(sample)
    rows = research.db.conn.execute(
        "SELECT payload_json FROM xhs_tasks WHERE type='detail'"
    ).fetchall()
    assert {json.loads(row[0])["note_id"] for row in rows} == {
        post["note_id"] for post in sample
    }


def test_prepare_respects_daily_detail_budget(research: ResearchService) -> None:
    for _ in range(5):
        research.prepare()
        research.db.conn.execute("UPDATE xhs_tasks SET status='failed' WHERE type='detail'")
        research.db.conn.commit()
    assert (
        research.db.conn.execute("SELECT count(*) FROM xhs_tasks WHERE type='detail'").fetchone()[0]
        == 14
    )
    assert research.prepare()["queued"] == 0


def test_async_generation_reuses_running_and_completed_cache_without_duplicate_calls(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    entered, release = threading.Event(), threading.Event()
    calls: list[dict[str, Any]] = []

    def generate(
        _: ModelClient, system: str, pack: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, int]]:
        calls.append(pack)
        entered.set()
        assert release.wait(2)
        return valid_report(pack["posts"]), {"total_tokens": 10}

    monkeypatch.setattr(ModelClient, "generate", generate)
    try:
        first = research.start()
        assert first["status"] == "running"
        assert entered.wait(1)
        assert research.start()["id"] == first["id"]
        assert len(calls) == 1
    finally:
        release.set()
    job = wait_job(research, first["id"])
    assert job["status"] == "complete"
    assert research.start()["id"] == first["id"]
    assert len(calls) == 1
    own_sources = [source for source in job["report"]["sources"] if source["role"] == "own"]
    assert own_sources
    assert all("xsec_token=synthetic-token" in source["url"] for source in own_sources)
    assert "synthetic-token" not in json.dumps(calls)
    assert all("url" not in post for pack in calls for post in pack["posts"])
    updated = research.sample()[0]
    research.creator.ingest(
        {"posts": [{**updated, "body": updated["body"] + " 再补充一个结果核对步骤。"}]}
    )
    assert research.state()["job"]["id"] == first["id"]
    assert research.state()["job"]["stale"] is True
    second = research.start()
    assert second["id"] != first["id"]
    assert wait_job(research, second["id"])["status"] == "complete"
    assert len(calls) == 2


def test_note_access_tokens_remain_local_and_never_enter_model_pack(
    research: ResearchService,
) -> None:
    sample = research.sample()
    pack = research.pack(sample)
    local_sample = research.state()["sample"]
    own_sources = [source for source in local_sample if source["role"] == "own"]
    assert own_sources
    assert all("xsec_token=synthetic-token" in source["url"] for source in own_sources)
    assert "synthetic-token" not in json.dumps(pack)
    assert "xsec_token" not in json.dumps(pack)
    assert all("url" not in post for post in pack["posts"])


def test_failed_generation_is_not_automatically_retried_or_raw_error_exposed(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    calls = []

    def fail(
        _: ModelClient, system: str, pack: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, int]]:
        calls.append(pack)
        raise RuntimeError("synthetic-sensitive-remote-content")

    monkeypatch.setattr(ModelClient, "generate", fail)
    first = research.start()
    failed = wait_job(research, first["id"])
    assert failed["status"] == "failed"
    assert "synthetic-sensitive" not in json.dumps(failed)
    for _ in range(3):
        assert research.state()["job"]["status"] == "failed"
    assert len(calls) == 1
    retry = research.start()
    assert retry["id"] != first["id"]
    assert wait_job(research, retry["id"])["status"] == "failed"
    assert len(calls) == 2


def test_invalid_model_quotes_fail_without_persisting_report(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill_bodies(research)

    def invalid(
        _: ModelClient, system: str, pack: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, int]]:
        report = valid_report(pack["posts"])
        report["positioning"]["evidence"][0]["quote"] = "模型虚构的句子"
        return report, {}

    monkeypatch.setattr(ModelClient, "generate", invalid)
    job = wait_job(research, research.start()["id"])
    assert job["status"] == "failed"
    assert job["report"] is None
    assert "原文引用校验" in job["error"]


def test_report_cache_is_owner_scoped_and_new_owner_does_not_see_old_report(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    monkeypatch.setattr(
        ModelClient, "generate", lambda self, system, pack: (valid_report(pack["posts"]), {})
    )
    old = wait_job(research, research.start()["id"])
    research.creator.setup({"creator_id": "new-owner"})
    assert research.state()["job"] is None
    assert research.state()["ready"] is False
    research.creator.ingest(
        {
            "posts": [
                {
                    "note_id": "new-own",
                    "creator_id": "new-owner",
                    "title": "AI检索比较",
                    "body": "先运行检索，再比较结果。",
                    "detail_read": True,
                }
            ]
        }
    )
    assert research.state()["ready"]
    new = wait_job(research, research.start()["id"])
    assert new["status"] == "complete"
    assert new["id"] != old["id"]


def test_missing_evidence_or_model_configuration_blocks_billable_calls(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No model request should be made")

    monkeypatch.setattr(ModelClient, "generate", unexpected)
    with pytest.raises(ValueError, match="正文"):
        research.start()
    fill_bodies(research)
    research.settings.save(ModelSettings())
    with pytest.raises(ValueError, match="配置模型"):
        research.start()


def test_restart_marks_inflight_job_failed_without_resubmission(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill_bodies(research)
    pack = research.pack(research.sample())
    settings = research.settings.read()
    fingerprint = research._fingerprint(pack, settings)
    research.db.conn.execute(
        "INSERT INTO research_jobs VALUES(?,?,?,?,?)",
        (
            "interrupted",
            "owner",
            fingerprint,
            "running",
            json.dumps({"id": "interrupted", "status": "running", "report": None}),
        ),
    )
    research.db.conn.commit()
    monkeypatch.setattr(
        ModelClient, "generate", lambda *args: (_ for _ in ()).throw(ModelError("must not run"))
    )
    restarted = ResearchService(research.creator, research.settings)
    try:
        job = restarted.state()["job"]
        assert job["status"] == "failed"
        assert "未自动重试" in job["error"]
    finally:
        restarted.close()


def test_prepared_sample_keeps_ids_and_order_when_detail_adds_dates_and_tags(
    research: ResearchService,
) -> None:
    research.prepare()
    before = research.sample()
    identities = [(post["note_id"], post["source_id"], post["role"]) for post in before]
    changed = before[1]
    research.creator.ingest(
        {
            "posts": [
                {
                    **changed,
                    "published_at": "2025-12-01T00:00:00Z",
                    "tags": ["旅行", "摄影"],
                    "body": "补读后得到的完整文字内容。",
                    "detail_read": True,
                }
            ]
        }
    )
    after = research.sample()
    assert [(post["note_id"], post["source_id"], post["role"]) for post in after] == identities
    enriched = next(post for post in after if post["note_id"] == changed["note_id"])
    assert enriched["tags"] == ["旅行", "摄影"]
    assert enriched["published_at"].startswith("2025-12-01")
    assert enriched["body"] == "补读后得到的完整文字内容。"
    assert enriched["detail_read"] is True
    pack = research.pack(after)
    assert pack["latest_source_id"] == changed["source_id"]
    assert pack["latest_source_id"] != after[0]["source_id"]
    report = valid_report(pack["posts"])
    assert validate_report(report, pack["posts"])["latest"]["source_id"] == changed["source_id"]
    report["latest"]["source_id"] = after[0]["source_id"]
    with pytest.raises(ValueError, match="Latest work"):
        validate_report(report, pack["posts"])


def test_new_work_only_enters_frozen_sample_after_explicit_reselection(
    research: ResearchService,
) -> None:
    research.select("representative")
    previous = [post["note_id"] for post in research.sample()]
    research.creator.ingest(
        {
            "posts": [
                {
                    "note_id": "new-publication",
                    "creator_id": "owner",
                    "title": "AI工具的新验证步骤",
                    "body": "使用另一份合成数据核对输出。",
                    "published_at": "2025-12-01T00:00:00Z",
                    "url": "https://www.xiaohongshu.com/explore/new-publication",
                }
            ]
        }
    )
    assert [post["note_id"] for post in research.sample()] == previous
    state = research.select("representative")
    assert state["sample"][0]["note_id"] == "new-publication"
    assert state["sample"][0]["source_id"] == "S1"
    assert len(state["sample"]) <= 7


def test_running_job_remains_visible_and_not_resubmitted_when_body_changes(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    entered, release = threading.Event(), threading.Event()
    calls: list[dict[str, Any]] = []

    def generate(
        _: ModelClient,
        system: str,
        pack: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        calls.append(deepcopy(pack))
        entered.set()
        assert release.wait(2)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    try:
        job = research.start()
        assert entered.wait(1)
        selected = research.sample()[0]
        new_body = selected["body"] + " 再补充一次边界条件验证。"
        research.creator.ingest({"posts": [{**selected, "body": new_body}]})
        visible = research.state()["job"]
        assert visible["id"] == job["id"]
        assert visible["status"] == "running"
        assert visible["stale"] is True
        with pytest.raises(ResearchBusy):
            research.start()
        assert len(calls) == 1
        assert calls[0]["posts"][0]["body"] != new_body
    finally:
        release.set()
    assert wait_job(research, job["id"])["status"] == "complete"
    assert research.state()["job"]["id"] == job["id"]
    assert research.state()["job"]["stale"] is True  # Visible history, never a current cache hit.
    assert len(calls) == 1


def test_frozen_sample_discards_unknown_and_stale_peers_from_model_pack(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    research.select("representative")
    assert any(post["role"] == "peer" for post in research.sample())
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 3, 1, tzinfo=UTC))
    # A frozen old selection is not an exemption from the publication window.
    assert all(post["role"] == "own" for post in research.pack(research.sample())["posts"])
    research.creator.ingest({"posts": [{
        "note_id": "unknown-peer", "creator_id": "unknown", "title": "AI检索示例",
        "body": "已经读取正文但页面未提供日期。", "detail_read": True,
    }]})
    research.include_active_peers()
    assert all(post["role"] == "own" for post in research.pack(research.sample())["posts"])


def test_own_only_report_is_allowed_and_discloses_missing_recent_peers(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 3, 1, tzinfo=UTC))
    calls = []

    def generate(_: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict[str, Any], dict]:
        calls.append(pack)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    state = research.state()
    assert state["ready"] is True
    assert state["coverage"]["peer_creators"] == 0
    assert "尚无近30天" in state["message"]
    job = wait_job(research, research.start()["id"])
    assert job["status"] == "complete"
    assert job["report"]["peers"] == []
    assert any("没有生成虚构同行比较" in item for item in job["report"]["limitations"])
    assert len(calls) == 1


def test_newly_verified_active_peer_can_fill_frozen_own_only_sample(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 3, 1, tzinfo=UTC))
    research.select("representative")
    previous = [post["note_id"] for post in research.sample()]
    assert all(post["role"] == "own" for post in research.sample())
    research.creator.ingest({"posts": [{
        "note_id": "new-peer", "creator_id": "recent-peer", "title": "AI检索验证",
        "body": "先给出操作步骤，再核对输出。", "detail_read": True,
        "published_at": "2025-02-28T00:00:00Z",
    }]})
    research.include_active_peers()
    selected = research.sample()
    assert [post["note_id"] for post in selected if post["role"] == "own"] == previous
    assert [post["note_id"] for post in selected if post["role"] == "peer"] == ["new-peer"]
    research.include_active_peers()
    assert research.sample() == selected


def test_filling_one_remaining_peer_slot_never_admits_two_new_accounts(
    research: ResearchService,
) -> None:
    research.db.conn.execute("DELETE FROM creator_posts WHERE note_id='peer1'")
    research.db.conn.commit()
    research.select("representative")
    existing = research.sample()
    assert [p["creator_id"] for p in existing if p["role"] == "peer"] == ["peer"]
    research.creator.ingest({"posts": [{
        "note_id": f"{creator}-note", "creator_id": creator, "title": "AI检索验证",
        "body": "先给出操作步骤，再核对输出。", "detail_read": True,
        "published_at": "2025-01-14T00:00:00Z",
    } for creator in ["aaa", "bbb"]]})
    research.include_active_peers()
    selected = research.sample()
    assert {p["creator_id"] for p in selected if p["role"] == "peer"} == {"peer", "aaa"}
    assert [p["note_id"] for p in selected if p["role"] == "own"] == [
        p["note_id"] for p in existing if p["role"] == "own"
    ]
