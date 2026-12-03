"""Mocked research workflow and evidence validation using synthetic notes only."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from rednote_creator import activity
from rednote_creator.database import Database
from rednote_creator.llm import ModelClient, ModelError, ModelSettings, SettingsStore
from rednote_creator.research import PROMPT_VERSION, ResearchBusy, ResearchService
from rednote_creator.research_schema import (
    latest_source_ids,
    validate_report,
    validation_diagnostics,
)
from rednote_creator.service import CreatorService


def valid_report(posts: list[dict[str, Any]]) -> dict[str, Any]:
    own = [post for post in posts if post["role"] == "own"]
    peers = {post["creator_id"]: post for post in posts if post["role"] == "peer"}

    def evidence(post: dict[str, Any]) -> list[dict[str, str]]:
        return [{"source_id": post["source_id"], "quote": post.get("body") or post["title"]}]

    def action(post: dict[str, Any]) -> dict[str, Any]:
        return {
            "action": "补充一个可验证例子",
            "reason": "让读者能复现操作",
            "evidence": evidence(post),
        }

    def revision(post: dict[str, Any]) -> dict[str, Any]:
        peer = next((p for p in peers.values() if p.get("body")), None)
        example = (
            {
                "creator_id": peer["creator_id"],
                "source_id": peer["source_id"],
                "quote": peer["body"],
                "practice": "先提出问题再展示验证步骤",
                "advantage": "读者容易核对方法是否适用",
            }
            if peer
            else None
        )
        return {
            "source_id": post["source_id"],
            "diagnosis": "可以补充结果验证",
            "changes": [
                {
                    **action(post),
                    "peer_example": example,
                    "benefit": "读者更容易检查结果",
                    "validation": "观察具体复现问题",
                }
            ],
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
        }

    indexed = {p["source_id"]: p for p in posts}
    return {
        "positioning": {
            "summary": "围绕个人工具实践展开",
            "identity": "个人实践记录者",
            "readers": "希望理解操作过程的读者",
            "distinctive_value": "记录实际验证步骤",
            "mainline": "从问题到验证的个人过程",
            "expression_style": "以个人经历叙述验证步骤",
            "evidence": evidence(own[0]),
        },
        "peer_search": [{
            "keyword": "工具实践 日记",
            "reason": "寻找以个人经历讲述实践过程的作者",
            "evidence": evidence(next((post for post in own if post.get("body")), own[0])),
        }],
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
                "relation": "writing_reference",
                "selection_reason": "可参考验证步骤的写法，不能凭共同AI主题确认同定位",
                "selection_evidence": evidence(own[0]) + evidence(post),
                "summary": "提供操作示范",
                "similarities": ["讨论工具实践"],
                "differences": ["示范不同流程"],
                "learn": [action(post)],
                "sources": "未披露，未知",
            }
            for creator_id, post in peers.items()
        ],
        "revisions": [revision(indexed[source]) for source in latest_source_ids(posts)],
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


def test_positioning_requires_five_bodies_but_revisions_stay_at_two(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    research.creator.ingest({"posts": [
        {"note_id": f"expanded-{i}", "creator_id": "owner", "title": f"个人实验观察{i}",
         "published_at": f"2025-01-0{i + 4}T00:00:00Z",
         "url": f"https://www.xiaohongshu.com/explore/expanded-{i}"}
        for i in range(2)
    ]})
    research.select("recent")
    selected = research.sample()
    latest_ids = {p["note_id"] for p in selected[:2]}
    research.creator.ingest({"posts": [
        {**p, "body": "先运行一步，再验证输出结果。", "detail_read": True}
        for p in selected if p["note_id"] in latest_ids or p["role"] == "peer"
    ]})
    state = research.state()
    assert state["coverage"]["own_posts"] == state["coverage"]["own_required_bodies"] == 5
    assert state["coverage"]["own_bodies"] == 2
    assert not state["ready"]

    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("Two readable own posts must not start a five-post positioning report")

    monkeypatch.setattr(ModelClient, "generate", unexpected)
    with pytest.raises(ValueError):
        research.start()
    fill_bodies(research)
    assert research.state()["ready"]
    pack = research.pack(research.sample())
    assert len(pack["revision_source_ids"]) == 2
    assert pack["title_overview"]["total_post_count"] == 5
    assert all(p["sample_reason"] for p in pack["posts"] if p["role"] == "own")
    validated = validate_report(valid_report(pack["posts"]), pack["posts"],
                                pack["revision_source_ids"])
    assert len(validated["own_content"]) == 5
    assert len(validated["revisions"]) == 2


def test_old_three_post_frozen_selection_expands_without_running_a_model(
    research: ResearchService,
) -> None:
    research.creator.ingest({"posts": [
        {"note_id": f"new-{i}", "creator_id": "owner", "title": "推荐算法工作日记",
         "published_at": f"2025-01-{i + 4:02}T00:00:00Z"}
        for i in range(7)
    ] + [
        {"note_id": "travel", "creator_id": "owner", "title": "登山露营的背包准备",
         "published_at": "2024-08-01T00:00:00Z"},
        {"note_id": "cooking", "creator_id": "owner", "title": "烘焙蛋糕的配方实验",
         "published_at": "2024-07-01T00:00:00Z"},
    ]})
    with research.db.conn:
        research.db.conn.execute("INSERT OR REPLACE INTO research_selection VALUES(?,?,?)", (
            "owner", "representative", json.dumps(["own0", "own1", "own2", "peer0", "peer1"]),
        ))
    sample = research.sample()
    own = [p for p in sample if p["role"] == "own"]
    assert [p["note_id"] for p in own[:5]] == [f"new-{i}" for i in range(6, 1, -1)]
    assert 5 <= len(own) <= 7 and len(sample) <= 11
    assert len(research.pack(sample)["revision_source_ids"]) == 2
    assert research.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0


def test_first_positioning_run_freezes_samples_without_invalidating_its_own_cache(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    research.creator.ingest({"posts": [
        {"note_id": f"work-{i}", "creator_id": "owner", "title": "算法工程师的工作日记",
         "published_at": f"2025-01-{i + 5:02}T00:00:00Z"}
        for i in range(5)
    ] + [{"note_id": "outdoor", "creator_id": "owner", "title": "登山露营见闻",
          "published_at": "2024-08-01T00:00:00Z"}]})
    fill_bodies(research)
    assert len([p for p in research.sample() if p["role"] == "own"]) == 7
    calls = []

    def generate(_: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict[str, Any], dict]:
        calls.append(pack)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    job = wait_job(research, research.start()["id"])
    assert job["status"] == "complete"
    assert not research.state()["job"]["stale"]
    assert research.start()["id"] == job["id"]
    assert len(calls) == 1


def test_research_state_keeps_samples_and_title_overview_in_one_account_snapshot(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    original = research.sample

    def switch_after_sampling() -> list[dict[str, Any]]:
        selected = original()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(research.creator.setup, {"creator_id": "other"}).result(timeout=5)
        return selected

    monkeypatch.setattr(research, "sample", switch_after_sampling)
    state = research.state()
    assert state["owner_id"] == "owner"
    assert state["ready"]
    assert state["title_overview"]["total_post_count"] == 3
    assert {p["creator_id"] for p in state["sample"] if p["role"] == "own"} == {"owner"}
    current = research.creator.owner()
    assert current is not None and current["creator_id"] == "other"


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
    item["revisions"][0]["source_id"] = peer["source_id"]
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


def test_search_plan_requires_own_body_evidence(research: ResearchService) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    own = next(post for post in posts if post["role"] == "own")
    peer = next(post for post in posts if post["role"] == "peer")
    for evidence in [
        {"source_id": peer["source_id"], "quote": peer["body"]},
        {"source_id": own["source_id"], "quote": own["title"]},
    ]:
        changed = deepcopy(raw)
        changed["peer_search"][0]["evidence"] = [evidence]
        with pytest.raises(ValueError):
            validate_report(changed, posts)
    for plan in ([], raw["peer_search"] * 4):
        changed = deepcopy(raw)
        changed["peer_search"] = plan
        with pytest.raises(ValueError):
            validate_report(changed, posts)


def test_completed_positioning_preserves_publication_evidence(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    monkeypatch.setattr(
        ModelClient, "generate", lambda _self, _prompt, pack: (valid_report(pack["posts"]), {}),
    )
    job = wait_job(research, research.start()["id"])
    assert job["status"] == "complete"
    report = job["report"]
    assert report["publication"]["post_count"] == 3
    assert report["publication"]["latest_published_at"] == "2025-01-03T00:00:00+00:00"
    assert all(item["published_at"] for item in report["sources"])
    assert all(item["body_hash"] for item in report["positioning_sources"])
    core = research.state()["core_positioning"]
    assert core["status"] == "ready"
    assert core["discovery"]["queries"][0]["keyword"] == "工具实践 日记"
    research.creator.ingest({"posts": [{
        "creator_id": "owner", "note_id": "own2", "title": "AI分类流程",
        "body": "修改后的正文与报告证据不同。", "detail_read": True,
    }]})
    changed = research.state()["core_positioning"]
    assert changed["status"] == "outdated"
    assert changed["publication"] == report["publication"]
    assert changed["positioning"] == report["positioning"]
    assert changed["discovery"]["queries"] == []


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
    research: ResearchService,
    include_detail_flag: bool,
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
    assert {json.loads(row[0])["note_id"] for row in rows} == {post["note_id"] for post in sample}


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
    assert job["validation_errors"] == [
        {
            "loc": ["positioning", "evidence", 0, "quote"],
            "type": "quote_mismatch",
        }
    ]
    assert "模型虚构的句子" not in json.dumps(job, ensure_ascii=False)


def test_invalid_peer_quote_keeps_only_independently_verified_positioning(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    calls = []

    def generate(
        _self: ModelClient, _prompt: str, pack: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        calls.append(pack)
        report = valid_report(pack["posts"])
        if len(calls) == 1:
            report["peers"][0]["learn"][0]["evidence"][0]["quote"] = "虚构的同行引文"
        return report, {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    first = wait_job(research, research.start()["id"])
    assert first["status"] == "complete" and first["report"]["partial"] is True
    assert first["report"]["peers"] == first["report"]["revisions"] == []
    assert first["validation_errors"][0]["type"] == "quote_mismatch"
    assert "虚构的同行引文" not in json.dumps(first, ensure_ascii=False)
    for _ in range(3):
        assert research.state()["core_positioning"]["status"] == "ready"
    assert len(calls) == 1  # Reading partial results never buys a second report.
    retry = wait_job(research, research.start()["id"])
    assert retry["id"] != first["id"]
    assert retry["status"] == "complete" and not retry["report"].get("partial")
    assert retry["report"]["revisions"] and retry["validation_errors"] == []


def test_partial_report_never_retains_invalid_positioning(
    research: ResearchService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)

    def generate(
        _self: ModelClient, _prompt: str, pack: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        report = valid_report(pack["posts"])
        report["own_content"][0]["strength"] = None
        report["positioning"]["evidence"][0]["quote"] = "虚构的定位引文"
        return report, {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    job = wait_job(research, research.start()["id"])
    assert job["status"] == "failed" and job["report"] is None
    assert research.state()["core_positioning"]["status"] == "missing"


def test_schema_diagnostics_persist_only_safe_paths_and_types(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)

    def invalid(
        _: ModelClient,
        system: str,
        pack: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        report = valid_report(pack["posts"])
        report["own_content"][0]["strength"] = {"private-input": "synthetic-sensitive-text"}
        report["private-model-field"] = "synthetic-sensitive-extra"
        return report, {"completion_tokens": 123}

    monkeypatch.setattr(ModelClient, "generate", invalid)
    job = wait_job(research, research.start()["id"])
    assert job["status"] == "failed"
    assert job["report"] is None
    assert job["usage"]["completion_tokens"] == 123
    assert job["validation_errors"] == [
        {"loc": ["own_content", 0, "strength"], "type": "string_type"},
        {"loc": ["<field>"], "type": "extra_forbidden"},
    ]
    saved = research.db.conn.execute(
        "SELECT data_json FROM research_jobs WHERE id=?", (job["id"],)
    ).fetchone()[0]
    assert "private-" not in saved
    assert "synthetic-sensitive" not in saved
    assert "input" not in json.dumps(job["validation_errors"])


def test_validation_diagnostics_are_bounded_and_unknown_errors_are_redacted(
    research: ResearchService,
) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    raw.update({f"secret-field-{index}": "private-text" for index in range(40)})
    with pytest.raises(ValueError) as failure:
        validate_report(raw, posts)
    diagnostics = validation_diagnostics(failure.value)
    assert len(diagnostics) == 20
    assert all(item == {"loc": ["<field>"], "type": "extra_forbidden"} for item in diagnostics)
    assert validation_diagnostics(ValueError("synthetic-private-failure")) == [
        {"loc": [], "type": "invalid_report"},
    ]


def test_successful_revalidation_clears_earlier_failure_metadata(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    monkeypatch.setattr(ModelClient, "generate", lambda self, system, pack: ({}, {}))
    job = wait_job(research, research.start()["id"])
    assert job["validation_errors"]
    assert job["error"]
    monkeypatch.setattr(
        ModelClient,
        "generate",
        lambda self, system, pack: (
            valid_report(pack["posts"]),
            {"completion_tokens": 123},
        ),
    )
    sample = research.sample()
    research._run(job, research.settings.read(), research.pack(sample), sample)
    completed = wait_job(research, job["id"])
    assert completed["status"] == "complete"
    assert completed["validation_errors"] == []
    assert completed["error"] == ""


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
    identities = {post["note_id"] for post in before}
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
    assert {post["note_id"] for post in after} == identities
    assert after[0]["note_id"] == changed["note_id"]
    enriched = next(post for post in after if post["note_id"] == changed["note_id"])
    assert enriched["tags"] == ["旅行", "摄影"]
    assert enriched["published_at"].startswith("2025-12-01")
    assert enriched["body"] == "补读后得到的完整文字内容。"
    assert enriched["detail_read"] is True
    pack = research.pack(after)
    assert pack["latest_source_id"] == after[0]["source_id"]
    assert pack["revision_source_ids"] == [p["source_id"] for p in after[:2]]
    report = valid_report(pack["posts"])
    assert validate_report(report, pack["posts"])["latest"]["source_id"] == after[0]["source_id"]
    report["revisions"][0]["source_id"] = after[2]["source_id"]
    with pytest.raises(ValueError, match="latest known works"):
        validate_report(report, pack["posts"])


def test_new_work_enters_frozen_sample_and_updates_revision_targets_without_reselection(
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
    sampled = research.sample()
    assert sampled[0]["note_id"] == "new-publication"
    assert previous[2] in {p["note_id"] for p in sampled}
    assert len(sampled) <= 7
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
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    research.select("representative")
    assert any(post["role"] == "peer" for post in research.sample())
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 3, 1, tzinfo=UTC))
    # A frozen old selection is not an exemption from the publication window.
    assert all(post["role"] == "own" for post in research.pack(research.sample())["posts"])
    research.creator.ingest(
        {
            "posts": [
                {
                    "note_id": "unknown-peer",
                    "creator_id": "unknown",
                    "title": "AI检索示例",
                    "body": "已经读取正文但页面未提供日期。",
                    "detail_read": True,
                }
            ]
        }
    )
    research.include_active_peers()
    assert all(post["role"] == "own" for post in research.pack(research.sample())["posts"])


def test_own_only_report_is_allowed_and_discloses_missing_recent_peers(
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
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
    research: ResearchService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill_bodies(research)
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 3, 1, tzinfo=UTC))
    research.select("representative")
    previous = [post["note_id"] for post in research.sample()]
    assert all(post["role"] == "own" for post in research.sample())
    research.creator.ingest(
        {
            "posts": [
                {
                    "note_id": "new-peer",
                    "creator_id": "recent-peer",
                    "title": "AI检索验证",
                    "body": "先给出操作步骤，再核对输出。",
                    "detail_read": True,
                    "published_at": "2025-02-28T00:00:00Z",
                }
            ]
        }
    )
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
    fill_bodies(research)
    research.select("representative")
    existing = research.sample()
    assert [p["creator_id"] for p in existing if p["role"] == "peer"] == ["peer"]
    research.creator.ingest(
        {
            "posts": [
                {
                    "note_id": f"{creator}-note",
                    "creator_id": creator,
                    "title": "AI检索验证",
                    "body": "先给出操作步骤，再核对输出。",
                    "detail_read": True,
                    "published_at": "2025-01-14T00:00:00Z",
                }
                for creator in ["aaa", "bbb"]
            ]
        }
    )
    research.include_active_peers()
    selected = research.sample()
    assert {p["creator_id"] for p in selected if p["role"] == "peer"} == {"peer", "aaa"}
    assert [p["note_id"] for p in selected if p["role"] == "own"] == [
        p["note_id"] for p in existing if p["role"] == "own"
    ]


def test_new_report_limits_revision_scope_and_actions(research: ResearchService) -> None:
    fill_bodies(research)
    pack = research.pack(research.sample())
    raw = valid_report(pack["posts"])
    assert pack["prompt_version"] == PROMPT_VERSION
    assert len(raw["revisions"]) == 2
    assert [r["source_id"] for r in raw["revisions"]] == pack["revision_source_ids"]
    wrong = deepcopy(raw)
    wrong["revisions"][1]["source_id"] = pack["posts"][2]["source_id"]
    with pytest.raises(ValueError, match="latest known works"):
        validate_report(wrong, pack["posts"], pack["revision_source_ids"])
    wrong = deepcopy(raw)
    wrong["revisions"][0]["changes"] *= 4
    with pytest.raises(ValueError):
        validate_report(wrong, pack["posts"])
    wrong = deepcopy(raw)
    wrong["revisions"][0]["changes"][0]["evidence"] = [
        {"source_id": pack["posts"][1]["source_id"], "quote": pack["posts"][1]["body"]}
    ]
    with pytest.raises(ValueError, match="misplaced"):
        validate_report(wrong, pack["posts"])


def test_positioning_rejects_source_inventory_adjacent_to_chinese(
    research: ResearchService,
) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    for text in ["S3把一天的经历串起来", "从S1看技术，再从S2看生活"]:
        raw["positioning"]["summary"] = text
        with pytest.raises(ValueError, match="synthesize"):
            validate_report(raw, posts)


def test_peer_relation_cannot_be_proven_from_shared_titles_only(research: ResearchService) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    own, peer = posts[0], next(p for p in posts if p["role"] == "peer")
    raw["peers"][0]["relation"] = "same_position"
    raw["peers"][0]["selection_evidence"] = [
        {"source_id": p["source_id"], "quote": p["title"]} for p in (own, peer)
    ]
    with pytest.raises(ValueError, match="Shared titles"):
        validate_report(raw, posts)
    raw["peers"][0]["selection_evidence"] = [
        {"source_id": p["source_id"], "quote": p["body"]} for p in (own, peer)
    ]
    assert validate_report(raw, posts)["peers"][0]["relation"] == "same_position"
    raw["peers"][0]["relation"] = "not_comparable"
    with pytest.raises(ValueError, match="Non-comparable"):
        validate_report(raw, posts)
    raw["peers"][0]["learn"] = []
    with pytest.raises(ValueError, match="learning example"):
        validate_report(raw, posts)
    for revision in raw["revisions"]:
        for change in revision["changes"]:
            change["peer_example"] = None
    assert validate_report(raw, posts)["peers"][0]["learn"] == []


def test_revision_peer_example_needs_that_peers_actual_body(research: ResearchService) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    example = raw["revisions"][0]["changes"][0]["peer_example"]
    assert example is not None
    example["quote"] = "没有出现在同行原文中的方法"
    with pytest.raises(ValueError, match="Peer example"):
        validate_report(raw, posts)
    raw = valid_report(posts)
    example = raw["revisions"][0]["changes"][0]["peer_example"]
    example["source_id"] = posts[0]["source_id"]
    example["creator_id"] = posts[0]["creator_id"]
    with pytest.raises(ValueError, match="Peer example"):
        validate_report(raw, posts)


def test_latest_two_missing_detail_blocks_ready_even_with_representative_bodies(
    research: ResearchService,
) -> None:
    fill_bodies(research)
    research.select("representative")
    stale_sample = research.sample()
    assert research.state()["ready"]
    research.creator.ingest(
        {
            "posts": [
                {
                    "note_id": "brand-new",
                    "creator_id": "owner",
                    "title": "个人日记",
                    "published_at": "2025-01-14T00:00:00Z",
                    "url": "https://www.xiaohongshu.com/explore/brand-new",
                }
            ]
        }
    )
    state = research.state()
    assert state["sample"][0]["note_id"] == "brand-new"
    assert state["ready"] is False
    assert len(state["sample"]) <= 7
    with pytest.raises(ValueError, match="最新稿件"):
        research.pack(stale_sample)


def test_old_cached_report_stays_readable_but_is_explicitly_legacy_stale(
    research: ResearchService,
) -> None:
    fill_bodies(research)
    raw = valid_report(research.pack(research.sample())["posts"])
    old = {"positioning": {"summary": "旧版定位", "evidence": []}, "latest": raw["revisions"][0]}
    job = {"id": "legacy", "status": "complete", "report": old}
    research.db.conn.execute(
        "INSERT INTO research_jobs VALUES(?,?,?,?,?)",
        ("legacy", "owner", "old-prompt-fingerprint", "complete", json.dumps(job)),
    )
    research.db.conn.commit()
    state = research.state()
    assert state["job"]["stale"] is True
    report = state["job"]["report"]
    assert report["legacy_format"] is True
    assert len(report["revisions"]) == 1
    assert report["positioning"]["summary"] == "旧版定位"
    saved = json.loads(
        research.db.conn.execute(
            "SELECT data_json FROM research_jobs WHERE id='legacy'"
        ).fetchone()[0]
    )
    assert "revisions" not in saved["report"]  # read adapter never rewrites source evidence


def test_undated_samples_never_become_fake_latest_revisions(research: ResearchService) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    for post in posts:
        if post["role"] == "own":
            post["published_at"] = None
    raw = valid_report(posts)
    assert raw["revisions"] == []
    assert validate_report(raw, posts)["latest"] is None


def test_concise_report_rejects_overlong_analysis_fields(research: ResearchService) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    fields = [
        (raw["own_content"][0], field, 100)
        for field in ("main_point", "structure", "strength", "weakness")
    ]
    fields.extend(
        [
            (raw["peers"][0], "summary", 160),
            (raw["revisions"][0], "diagnosis", 160),
            (raw["revisions"][0], "opening", 200),
            (raw["revisions"][0], "closing", 120),
            (raw["revisions"][0], "experiment", 120),
        ]
    )
    change = raw["revisions"][0]["changes"][0]
    fields.extend((change, field, 160) for field in ("action", "reason"))
    fields.extend((change, field, 120) for field in ("benefit", "validation"))
    fields.extend((change["peer_example"], field, 120) for field in ("practice", "advantage"))
    for target, field, limit in fields:
        previous = target[field]
        target[field] = "字" * limit
        validate_report(raw, posts)
        target[field] += "字"
        with pytest.raises(ValueError, match="too_long"):
            validate_report(raw, posts)
        target[field] = previous


def test_concise_report_limits_peer_and_rewrite_lists(research: ResearchService) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    peer, revision = raw["peers"][0], raw["revisions"][0]
    fields = [
        (peer, "similarities", 2),
        (peer, "differences", 2),
        (peer, "learn", 2),
        (revision, "title_options", 2),
        (revision, "outline", 4),
        (revision, "audience", 1),
    ]
    for target, field, limit in fields:
        previous = target[field]
        target[field] = [previous[0]] * limit
        validate_report(raw, posts)
        target[field].append(previous[0])
        with pytest.raises(ValueError, match="too_long"):
            validate_report(raw, posts)
        target[field] = previous


def test_peer_learning_accepts_bounded_benefit_and_validation_without_weakening_evidence(
    research: ResearchService,
) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    raw = valid_report(posts)
    action = raw["peers"][0]["learn"][0]
    action.update(benefit="读者可以核对每一步的结果", validation="观察读者是否能复现")
    result = validate_report(raw, posts)
    assert result["peers"][0]["learn"][0]["benefit"] == action["benefit"]
    assert result["peers"][0]["learn"][0]["validation"] == action["validation"]
    action["benefit"] = "字" * 121
    with pytest.raises(ValueError, match="too_long"):
        validate_report(raw, posts)
    action["benefit"] = None
    action["validation"] = None
    assert validate_report(raw, posts)["peers"][0]["learn"][0]["benefit"] is None
    action["evidence"][0]["quote"] = "这是未提供的同行原文"
    with pytest.raises(ValueError, match="Quote not present"):
        validate_report(raw, posts)


def test_peer_learning_accepts_bilateral_quotes_but_requires_the_selected_peer(
    research: ResearchService,
) -> None:
    fill_bodies(research)
    posts = research.pack(research.sample())["posts"]
    peer = next(post for post in posts if post["role"] == "peer")
    posts.append({**peer, "creator_id": "other-peer", "source_id": "S99"})
    raw = valid_report(posts)
    learning = raw["peers"][0]["learn"][0]
    own_quote = {"source_id": posts[0]["source_id"], "quote": posts[0]["body"]}
    peer_quote = learning["evidence"][0]
    learning["evidence"] = [own_quote, peer_quote]
    assert validate_report(raw, posts)["peers"][0]["learn"][0]["evidence"] == [
        own_quote,
        peer_quote,
    ]
    learning["evidence"] = [own_quote]
    with pytest.raises(ValueError, match="selected peer"):
        validate_report(raw, posts)
    learning["evidence"] = [peer_quote, {"source_id": "S99", "quote": peer["body"]}]
    with pytest.raises(ValueError, match="misplaced source"):
        validate_report(raw, posts)


def test_previous_focused_report_is_legacy_after_prompt_upgrade(research: ResearchService) -> None:
    fill_bodies(research)
    pack = research.pack(research.sample())
    previous = {**pack, "prompt_version": "6"}
    report = {**valid_report(pack["posts"]), "prompt_version": "6"}
    job = {"id": "version-six", "status": "complete", "report": report, "prompt_version": "6"}
    old_key = research._fingerprint(previous, research.settings.read())
    assert old_key != research._fingerprint(pack, research.settings.read())
    research.db.conn.execute(
        "INSERT INTO research_jobs VALUES(?,?,?,?,?)",
        ("version-six", "owner", old_key, "complete", json.dumps(job)),
    )
    research.db.conn.commit()
    state = research.state()
    assert state["prompt_version"] == PROMPT_VERSION
    assert state["job"]["stale"] is True
    assert state["job"]["report"]["legacy_format"] is True
    assert len(state["job"]["report"]["revisions"]) == 2
