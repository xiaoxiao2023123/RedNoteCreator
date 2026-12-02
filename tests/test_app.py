"""Real standalone HTTP workflow, browser guards, and durable queue behavior."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rednote_creator.app import create_app
from rednote_creator.database import Database
from rednote_creator.queue import TaskQueue

HEADERS = {"X-RedNoteCreator": "1"}
EXTENSION_ORIGIN = "chrome-extension://" + "a" * 32


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    with TestClient(
        create_app(tmp_path, task_interval_seconds=0), base_url="http://127.0.0.1:18421"
    ) as client:
        yield client


def test_local_api_flow_and_canonical_terminal_replay(client: TestClient) -> None:
    assert client.get("/api/health").json()["name"] == "RedNoteCreator"
    assert (
        client.post("/api/creator/setup", json={"creator_id": "owner"}, headers=HEADERS).status_code
        == 200
    )
    task = client.get("/api/tasks/next", headers=HEADERS).json()
    assert task["creator_url"] == "https://www.xiaohongshu.com/user/profile/owner"
    result = {
        "task_id": task["id"],
        "status": "ok",
        "notes": [
            {
                "note_id": "one",
                "creator_id": "owner",
                "title": "AI 工具入门",
                "body": "第一步操作",
                "published_at": "2025-01-01T00:00:00Z",
            }
        ],
    }
    assert client.post("/api/tasks/result", json=result, headers=HEADERS).json()["ok"]
    changed = {**result, "notes": [{"note_id": "two", "creator_id": "owner", "title": "不应写入"}]}
    assert client.post("/api/tasks/result", json=changed, headers=HEADERS).json()["ignored"]
    state = client.get("/api/creator/state").json()
    assert state["coverage"]["own_posts"] == 1
    assert state["report"]["latest_post"]["note_id"] == "one"
    assert any(task["type"] == "search" for task in state["tasks"])


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        "http://127.0.0.1:1234",
        "http://127.0.0.1.evil.example:18421",
        "chrome-extension://not-a-valid-id",
    ],
)
def test_rejects_foreign_origins_even_with_write_header(client: TestClient, origin: str) -> None:
    response = client.post(
        "/api/creator/setup", json={"creator_id": "owner"}, headers={**HEADERS, "Origin": origin}
    )
    assert response.status_code == 403


def test_rejects_rebinding_hosts_and_mutations_without_header(client: TestClient) -> None:
    assert client.get("/api/creator/state", headers={"Host": "evil.example"}).status_code == 403
    assert client.post("/api/creator/setup", json={"creator_id": "owner"}).status_code == 403
    assert client.get("/api/tasks/next").status_code == 403
    assert (
        client.post(
            "/api/creator/setup",
            json={"creator_id": "owner"},
            headers={**HEADERS, "Origin": "http://127.0.0.1:18421"},
        ).status_code
        == 200
    )


def test_extension_preflight_and_cors(client: TestClient) -> None:
    headers = {
        "Origin": EXTENSION_ORIGIN,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-rednotecreator",
    }
    response = client.options("/api/creator/ingest", headers=headers)
    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == EXTENSION_ORIGIN
    response = client.post(
        "/api/creator/setup",
        json={"creator_id": "owner"},
        headers={**HEADERS, "Origin": EXTENSION_ORIGIN},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == EXTENSION_ORIGIN
    assert (
        client.options(
            "/api/creator/ingest", headers={**headers, "Origin": "https://www.xiaohongshu.com"}
        ).status_code
        == 403
    )


def test_rate_cooldown_survives_restart_and_failed_retry_is_explicit(tmp_path: Path) -> None:
    app = create_app(tmp_path, task_interval_seconds=0)
    with TestClient(app, base_url="http://127.0.0.1:18421") as client:
        client.post("/api/creator/setup", json={"creator_id": "owner"}, headers=HEADERS)
        task = client.get("/api/tasks/next", headers=HEADERS).json()
        assert (
            client.post(
                "/api/tasks/result",
                json={
                    "task_id": task["id"],
                    "status": "rate_limited",
                    "error": "visible risk control",
                },
                headers=HEADERS,
            ).status_code
            == 200
        )
        assert app.state.creator_service.discover()["queued"] == 0
        task_state = client.get("/api/creator/state").json()["tasks"][0]
        assert task_state["error"] == "visible risk control"
        assert client.post("/api/creator/discover", headers=HEADERS).json()["queued"] == 1
    with TestClient(
        create_app(tmp_path, task_interval_seconds=0), base_url="http://127.0.0.1:18421"
    ) as client:
        response = client.get("/api/tasks/next", headers=HEADERS)
        assert response.status_code == 204
        assert int(response.headers["retry-after"]) > 3500


def test_old_owner_queue_and_late_result_are_isolated(client: TestClient) -> None:
    client.post("/api/creator/setup", json={"creator_id": "first"}, headers=HEADERS)
    old = client.get("/api/tasks/next", headers=HEADERS).json()
    client.post("/api/creator/setup", json={"creator_id": "second"}, headers=HEADERS)
    task = client.get("/api/tasks/next", headers=HEADERS).json()
    assert task["creator_owner_id"] == "second"
    result = client.post(
        "/api/tasks/result",
        json={
            "task_id": old["id"],
            "status": "ok",
            "notes": [{"note_id": "one", "creator_id": "first", "title": "old"}],
        },
        headers=HEADERS,
    )
    assert result.json()["ignored"]
    assert client.get("/api/creator/state").json()["coverage"]["peer_posts"] == 0


def test_staged_first_result_is_replayed_after_interrupted_ingestion(tmp_path: Path) -> None:
    db = Database(tmp_path / "creator.db")
    queue = TaskQueue(db, interval_seconds=0)
    task_id = queue.enqueue_with_id("creator", {"creator_owner_id": "owner"})
    assert task_id
    queue.next_pending("owner")
    first = {"task_id": task_id, "status": "ok", "notes": [{"note_id": "first"}]}
    queue.stage_result(first, "owner")
    db.close()
    queue = TaskQueue(db, interval_seconds=0)
    canonical, ignored = queue.stage_result({"task_id": task_id, "status": "failed"}, "owner")
    assert not ignored
    assert canonical == first
    queue.complete(task_id, canonical["status"])
    assert (
        json.loads(
            db.conn.execute("SELECT result_json FROM xhs_tasks WHERE id=?", (task_id,)).fetchone()[
                0
            ]
        )
        == first
    )
    db.close()


def test_claim_interval_is_persistent_and_expired_tabs_fail(tmp_path: Path) -> None:
    db = Database(tmp_path / "creator.db")
    queue = TaskQueue(db, interval_seconds=60)
    first = queue.enqueue_with_id("creator", {"creator_owner_id": "owner"})
    queue.enqueue_with_id("search", {"creator_owner_id": "owner", "keyword": "AI"})
    assert queue.next_pending("owner")["id"] == first
    db.close()

    queue = TaskQueue(db)
    assert queue.next_pending("owner") is None
    assert queue.delay() > 50
    db.conn.execute("UPDATE xhs_tasks SET claimed_at=? WHERE id=?", (time.time() - 301, first))
    db.conn.commit()
    queue.next_pending("owner")
    assert (
        db.conn.execute("SELECT status FROM xhs_tasks WHERE id=?", (first,)).fetchone()[0]
        == "failed"
    )
    db.close()


@pytest.mark.parametrize(("remaining", "expected"), [(0, "60"), (1, "1"), (37, "37")])
def test_next_task_idle_polling_and_exact_wait_boundaries(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    remaining: int,
    expected: str,
) -> None:
    monkeypatch.setattr(client.app.state.creator_service.queue, "delay", lambda: remaining)
    response = client.get("/api/tasks/next", headers=HEADERS)
    assert response.status_code == 204
    assert response.headers["retry-after"] == expected
