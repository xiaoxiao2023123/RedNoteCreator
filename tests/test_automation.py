"""Durable automatic analysis with synthetic evidence and no provider requests."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_research import valid_report, wait_job

from rednote_creator import activity
from rednote_creator.api import create_router
from rednote_creator.automation import AutomaticResearch
from rednote_creator.database import Database
from rednote_creator.llm import ModelClient, ModelError, ModelSettings, SettingsStore
from rednote_creator.research import ResearchService
from rednote_creator.service import CreatorService


def local_settings(model: str = "synthetic", *, enabled: bool = True) -> ModelSettings:
    return ModelSettings(
        provider="ollama", base_url="http://127.0.0.1:11434/v1", model=model,
        auto_analyze=enabled,
    )


def post(note_id: str, creator_id: str, *, read: bool = True) -> dict[str, Any]:
    return {
        "note_id": note_id, "creator_id": creator_id, "title": f"AI检索实践 {note_id}",
        "body": "先提出问题，再验证输出并列出限制。" if read else "",
        "detail_read": read, "published_at": "2025-01-10T00:00:00Z",
        "url": f"https://www.xiaohongshu.com/explore/{note_id}",
    }


@pytest.fixture
def automatic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[AutomaticResearch]:
    monkeypatch.setattr(activity, "current_time", lambda: datetime(2025, 1, 15, tzinfo=UTC))

    def no_network(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("This test must not contact any model endpoint")

    monkeypatch.setattr(ModelClient, "_request", no_network)
    monkeypatch.setattr(ModelClient, "catalog", lambda _: {
        "ok": True, "models": [
            {"id": "synthetic", "name": "Synthetic"},
            {"id": "another", "name": "Another synthetic"},
        ],
    })
    db = Database(tmp_path / "creator.db")
    db.initialize()
    creator = CreatorService(db)
    creator.setup({"creator_id": "owner"})
    creator.ingest({"posts": [post("own-a", "owner"), post("own-b", "owner"),
                              post("peer-a", "peer")]})
    research = ResearchService(creator, SettingsStore(tmp_path / "model.json"))
    engine = AutomaticResearch(research)
    try:
        yield engine
    finally:
        engine.close()
        research.close()
        db.close()


def current_job(automatic: AutomaticResearch) -> str:
    row = automatic.db.conn.execute(
        "SELECT job_id FROM research_auto WHERE owner_id=? AND config_key=?",
        (automatic._owner(), automatic._key()),
    ).fetchone()
    assert row and row[0]
    return str(row[0])


def finish(automatic: AutomaticResearch) -> dict[str, Any]:
    job = wait_job(automatic.research, current_job(automatic))
    automatic.tick()
    return job


def test_save_arms_once_ticks_refresh_and_restart_never_regenerate(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    entered, release = threading.Event(), threading.Event()

    def generate(_: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        calls.append(pack)
        entered.set()
        assert release.wait(2)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    assert automatic.state()["status"] == "off"
    automatic.configure(local_settings())
    try:
        automatic.tick()
        assert entered.wait(1)
        for _ in range(3):
            automatic.tick()
            assert automatic.research.state()["automation"]["status"] == "running"
        assert len(calls) == 1
    finally:
        release.set()
    assert finish(automatic)["status"] == "complete"
    original = current_job(automatic)
    automatic.configure(local_settings())
    for _ in range(3):
        automatic.tick()
    assert current_job(automatic) == original
    assert len(calls) == 1

    restarted_research = ResearchService(automatic.research.creator, automatic.research.settings)
    restarted = AutomaticResearch(restarted_research)
    try:
        restarted.tick()
        assert restarted.state()["status"] == "complete"
        assert current_job(restarted) == original
        assert len(calls) == 1
    finally:
        restarted.close()
        restarted_research.close()


def test_automatic_jobs_are_scoped_by_owner_and_model_configuration(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, set[str]]] = []

    def generate(client: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        calls.append((client.settings.model, {
            item["creator_id"] for item in pack["posts"] if item["role"] == "own"
        }))
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    automatic.configure(local_settings())
    automatic.tick()
    assert finish(automatic)["status"] == "complete"
    automatic.research.creator.setup({"creator_id": "new-owner"})
    automatic.research.creator.ingest({"posts": [post("new-own", "new-owner")]})
    assert automatic.state()["status"] == "preparing"
    automatic.tick()
    assert finish(automatic)["status"] == "complete"
    automatic.configure(local_settings("another"))
    automatic.tick()
    assert finish(automatic)["status"] == "complete"
    assert calls == [("synthetic", {"owner"}), ("synthetic", {"new-owner"}),
                     ("another", {"new-owner"})]
    automatic.configure(local_settings())
    automatic.tick()
    assert len(calls) == 3


def test_changing_model_while_running_does_not_attach_old_job_to_new_configuration(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered, release = threading.Event(), threading.Event()
    calls: list[str] = []

    def generate(client: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        calls.append(client.settings.model)
        if client.settings.model == "synthetic":
            entered.set()
            assert release.wait(2)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    automatic.configure(local_settings())
    try:
        automatic.tick()
        assert entered.wait(1)
        first_id = current_job(automatic)
        automatic.configure(local_settings("another"))
        automatic.tick()
        assert automatic.state()["status"] not in {"failed", "complete"}
        row = automatic.db.conn.execute(
            "SELECT job_id FROM research_auto WHERE owner_id=? AND config_key=?",
            (automatic._owner(), automatic._key()),
        ).fetchone()
        assert row is None or row[0] != first_id
        assert calls == ["synthetic"]
    finally:
        release.set()
    assert wait_job(automatic.research, first_id)["status"] == "complete"
    automatic.tick()
    assert finish(automatic)["status"] == "complete"
    assert calls == ["synthetic", "another"]


@pytest.mark.parametrize("change", ["owner", "model"])
def test_manual_run_attaches_to_submission_identity_even_if_current_settings_change(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    automatic.configure(local_settings())
    submitted_key = automatic._key()
    monkeypatch.setattr(ModelClient, "generate", lambda self, system, pack: (
        valid_report(pack["posts"]), {},
    ))
    original = automatic.research.start

    def start(**kwargs: Any) -> dict[str, Any]:
        job = original(**kwargs)
        if change == "owner":
            automatic.research.creator.setup({"creator_id": "another-owner"})
        else:
            automatic.configure(local_settings("another"))
        return job

    monkeypatch.setattr(automatic.research, "start", start)
    app = FastAPI()
    app.include_router(create_router(automatic.research.creator, automatic.research, automatic))
    with TestClient(app) as client:
        response = client.post("/api/creator/research-run")
    assert response.status_code == 202
    records = automatic.db.conn.execute(
        "SELECT owner_id,config_key FROM research_auto WHERE job_id=?",
        (response.json()["id"],),
    ).fetchall()
    assert [(row[0], row[1]) for row in records] == [("owner", submitted_key)]


def test_switching_owner_while_another_report_runs_waits_without_consuming_first_analysis(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered, release = threading.Event(), threading.Event()
    calls: list[str] = []

    def generate(_: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        owner = next(post["creator_id"] for post in pack["posts"] if post["role"] == "own")
        calls.append(owner)
        if owner == "owner":
            entered.set()
            assert release.wait(2)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    automatic.configure(local_settings())
    try:
        automatic.tick()
        assert entered.wait(1)
        first_id = current_job(automatic)
        automatic.research.creator.setup({"creator_id": "new-owner"})
        automatic.research.creator.ingest({"posts": [post("new-own", "new-owner")]})
        automatic.tick()
        assert automatic.state()["status"] not in {"failed", "complete"}
        assert calls == ["owner"]
    finally:
        release.set()
    assert wait_job(automatic.research, first_id)["status"] == "complete"
    automatic.tick()
    assert finish(automatic)["status"] == "complete"
    assert calls == ["owner", "new-owner"]


def test_failed_generation_is_terminal_until_explicit_manual_retry(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def fail(_: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        calls.append(pack)
        raise ModelError("模型服务限流，请稍后手动重试")

    monkeypatch.setattr(ModelClient, "generate", fail)
    automatic.configure(local_settings())
    automatic.tick()
    assert finish(automatic)["status"] == "failed"
    for _ in range(3):
        automatic.tick()
        automatic.configure(local_settings())
    assert automatic.state()["status"] == "failed"
    assert len(calls) == 1


def test_failed_detail_collection_does_not_loop_or_generate_without_evidence(
    automatic: AutomaticResearch,
) -> None:
    # Replace the synthetic workspace with unread notes before arming.
    automatic.db.conn.execute("DELETE FROM creator_posts")
    automatic.db.conn.commit()
    automatic.research.creator.ingest({"posts": [post("unread", "owner", read=False)]})
    automatic.configure(local_settings())
    automatic.tick()
    assert automatic.state()["status"] == "waiting_evidence"
    automatic.db.conn.execute("UPDATE xhs_tasks SET status='failed'")
    automatic.db.conn.commit()
    count = automatic.db.conn.execute("SELECT count(*) FROM xhs_tasks").fetchone()[0]
    for _ in range(4):
        automatic.tick()
    assert automatic.state()["status"] == "failed"
    assert automatic.db.conn.execute("SELECT count(*) FROM xhs_tasks").fetchone()[0] == count
    assert automatic.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0


def test_disabled_or_missing_credentials_never_submit_generation(
    automatic: AutomaticResearch,
) -> None:
    automatic.configure(local_settings(enabled=False))
    automatic.tick()
    assert automatic.state()["status"] == "off"
    # Even an explicitly armed but subsequently damaged/cleared configuration
    # cannot make a billable model call.
    automatic.research.settings.save(ModelSettings())
    automatic.arm()
    automatic.tick()
    assert automatic.state()["status"] == "off"
    assert automatic.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0


def test_automatic_activation_waits_for_an_account_without_generation(
    automatic: AutomaticResearch,
) -> None:
    automatic.db.conn.execute("DELETE FROM creator_workspace")
    automatic.db.conn.commit()
    automatic.configure(local_settings())
    automatic.tick()
    assert automatic.state()["status"] == "waiting_account"
    assert automatic.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0


def test_dispatch_interrupted_by_restart_is_not_replayed(
    automatic: AutomaticResearch,
) -> None:
    automatic.configure(local_settings())
    automatic._update("dispatching", "synthetic interruption")
    restarted = AutomaticResearch(automatic.research)
    try:
        restarted.tick()
        assert restarted.state()["status"] == "failed"
        assert "未自动重发" in restarted.state()["message"]
        assert automatic.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0
    finally:
        restarted.close()


def test_owner_switch_during_preparation_cannot_dispatch_the_wrong_account(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    automatic.configure(local_settings())
    original = automatic.research.state

    def changed_state() -> dict[str, Any]:
        snapshot = original()
        automatic.research.creator.setup({"creator_id": "another-owner"})
        return snapshot

    monkeypatch.setattr(automatic.research, "state", changed_state)
    automatic.tick()
    assert automatic.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0
    assert automatic.state()["status"] == "preparing"


def test_own_only_generation_waits_for_bounded_collection_then_runs_once(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    automatic.db.conn.execute("DELETE FROM creator_posts WHERE creator_id!='owner'")
    automatic.db.conn.commit()
    calls = []

    def generate(_: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        calls.append(pack)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    automatic.configure(local_settings())
    automatic.tick()
    assert automatic.state()["status"] == "waiting_evidence"
    assert calls == []
    automatic.db.conn.execute("UPDATE xhs_tasks SET status='completed'")
    automatic.db.conn.commit()
    automatic.tick()
    job = finish(automatic)
    assert job["status"] == "complete"
    assert job["report"]["peers"] == []
    assert "没有生成虚构同行比较" in json.dumps(job, ensure_ascii=False)
    automatic.tick()
    assert len(calls) == 1


@pytest.mark.parametrize("already_complete", [False, True])
def test_damaged_configuration_recovers_without_losing_first_run_identity(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch, already_complete: bool,
) -> None:
    calls = []

    def generate(_: ModelClient, system: str, pack: dict[str, Any]) -> tuple[dict, dict]:
        calls.append(pack)
        return valid_report(pack["posts"]), {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    automatic.configure(local_settings())
    if already_complete:
        automatic.tick()
        assert finish(automatic)["status"] == "complete"
    automatic.research.settings.path.write_text("invalid synthetic-private-credential")
    assert automatic.state()["status"] == "off"
    snapshot = automatic.research.state()
    assert snapshot["settings_error"]
    assert "synthetic-private" not in json.dumps(snapshot)
    if already_complete:
        assert snapshot["job"]["report"]
        assert snapshot["job"]["stale"]
    for _ in range(3):
        automatic.tick()
    assert len(calls) == int(already_complete)
    automatic.configure(local_settings())
    automatic.tick()
    assert finish(automatic)["status"] == "complete"
    assert not automatic.research.state()["settings_error"]
    assert len(calls) == 1


def test_model_switch_during_preparation_cannot_dispatch_a_different_configuration(
    automatic: AutomaticResearch, monkeypatch: pytest.MonkeyPatch,
) -> None:
    automatic.configure(local_settings())
    original = automatic.research.state

    def changed_state() -> dict[str, Any]:
        snapshot = original()
        automatic.research.settings.save(local_settings("another"))
        return snapshot

    monkeypatch.setattr(automatic.research, "state", changed_state)
    automatic.tick()
    assert automatic.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0


def test_submission_rechecks_model_identity_before_creating_a_paid_job(
    automatic: AutomaticResearch,
) -> None:
    automatic.configure(local_settings())
    previous_key = automatic._key()
    automatic.research.settings.save(local_settings("another"))
    with pytest.raises(ValueError, match="模型配置已切换"):
        automatic.research.start(expected_owner="owner", expected_config_key=previous_key)
    assert automatic.db.conn.execute("SELECT count(*) FROM research_jobs").fetchone()[0] == 0
