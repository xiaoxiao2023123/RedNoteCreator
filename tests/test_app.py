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


def test_upgrade_revalidates_html_and_modules_without_caching_account_data(
    client: TestClient,
) -> None:
    for path in ("/", "/studio.js", "/research.js", "/research-view-model.js"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-cache"
    assert client.get("/api/creator/research-state").headers["Cache-Control"] == "no-store"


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
    assert not any(task["type"] == "search" for task in state["tasks"])
    assert state["core_positioning"]["status"] == "missing"
    assert state["discovery_plan"]["status"] == "waiting_positioning"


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


def test_performance_routes_keep_local_guards_and_capabilities(client: TestClient) -> None:
    assert client.get("/api/creator/performance").status_code == 200
    assert client.get(
        "/api/creator/performance", headers={"Origin": "https://creator.xiaohongshu.com"},
    ).status_code == 403
    for route in ("performance-snapshots", "performance-settings", "performance-topic",
                  "performance-sync-result"):
        assert client.post(f"/api/creator/{route}", json={}).status_code == 403
    client.get("/api/tasks/next?capabilities=detail,performance", headers=HEADERS)
    collector = client.get("/api/health").json()["collector"]
    assert collector["supports_detail"] is True
    assert collector["supports_performance"] is True
    client.get("/api/tasks/next", headers=HEADERS)
    collector = client.get("/api/health").json()["collector"]
    assert collector["supports_performance"] is False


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


def enqueue_detail(client: TestClient) -> str:
    """Leave one synthetic detail job after completing the normal setup job."""
    assert client.post(
        "/api/creator/setup", json={"creator_id": "owner"}, headers=HEADERS,
    ).status_code == 200
    setup_task = client.get("/api/tasks/next", headers=HEADERS).json()
    assert client.post(
        "/api/tasks/result", headers=HEADERS,
        json={"task_id": setup_task["id"], "status": "empty"},
    ).status_code == 200
    task_id = client.app.state.creator_service.queue.enqueue_with_id("detail", {
        "note_id": "a" * 24, "creator_id": "owner", "creator_owner_id": "owner",
        "note_url": "https://www.xiaohongshu.com/explore/" + "a" * 24
                    + "?xsec_token=synthetic-token",
    })
    assert isinstance(task_id, str)
    return task_id


def test_legacy_extension_skips_details_and_can_still_claim_search(client: TestClient) -> None:
    detail_id = enqueue_detail(client)
    service = client.app.state.creator_service
    search_id = service.queue.enqueue_with_id(
        "search", {"creator_owner_id": "owner", "keyword": "合成内容"},
    )
    legacy_task = client.get("/api/tasks/next", headers=HEADERS)
    assert legacy_task.status_code == 200
    assert legacy_task.json()["id"] == search_id
    assert client.get("/api/tasks/next", headers=HEADERS).status_code == 204
    assert service.db.conn.execute(
        "SELECT status FROM xhs_tasks WHERE id=?", (detail_id,),
    ).fetchone()[0] == "pending"

    upgraded_task = client.get("/api/tasks/next?capabilities=detail", headers=HEADERS)
    assert upgraded_task.status_code == 200
    assert upgraded_task.json()["id"] == detail_id
    assert upgraded_task.json()["note_url"].endswith("?xsec_token=synthetic-token")


@pytest.mark.parametrize("override", [
    {"creator_id": "other-author"}, {"note_id": "b" * 24}, {"detail_read": False},
])
def test_detail_receipt_rejects_wrong_identity_and_card_evidence(
    client: TestClient, override: dict[str, object],
) -> None:
    task_id = enqueue_detail(client)
    assert client.get(
        "/api/tasks/next?capabilities=detail", headers=HEADERS,
    ).json()["id"] == task_id
    receipt = {"task_id": task_id, "status": "ok", "notes": [{
        "note_id": "a" * 24, "creator_id": "owner", "title": "合成内容",
        "body": "待校验正文", "detail_read": True, **override,
    }]}
    response = client.post("/api/tasks/result", json=receipt, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["ok"] is True
    service = client.app.state.creator_service
    row = service.db.conn.execute(
        "SELECT status,result_json FROM xhs_tasks WHERE id=?", (task_id,),
    ).fetchone()
    assert row["status"] == "failed"
    assert json.loads(row["result_json"])["error"] == "detail_identity_or_evidence_mismatch"
    assert service._rows("creator_posts") == []
    assert client.post(
        "/api/tasks/result", json=receipt, headers=HEADERS,
    ).json()["ignored"] is True


@pytest.mark.parametrize("body", ["真正的详情正文", ""])
def test_matching_detail_receipt_accepts_read_evidence_even_without_caption(
    client: TestClient, body: str,
) -> None:
    task_id = enqueue_detail(client)
    assert client.get(
        "/api/tasks/next?capabilities=detail", headers=HEADERS,
    ).json()["id"] == task_id
    result = client.post("/api/tasks/result", headers=HEADERS, json={
        "task_id": task_id, "status": "ok", "notes": [{
            "note_id": "a" * 24, "creator_id": "owner", "title": "合成内容",
            "body": body, "detail_read": True,
        }],
    })
    assert result.status_code == 200
    assert result.json()["ok"] is True
    service = client.app.state.creator_service
    assert service._rows("creator_posts")[0]["body"] == body
    assert service._rows("creator_posts")[0]["detail_read"] is True
    assert service.db.conn.execute(
        "SELECT status FROM xhs_tasks WHERE id=?", (task_id,),
    ).fetchone()[0] == "completed"


def test_permanent_author_conflict_closes_receipt_without_blocking_next_task(
    client: TestClient,
) -> None:
    client.post("/api/creator/setup", json={"creator_id": "owner"}, headers=HEADERS)
    service = client.app.state.creator_service
    service.ingest({"posts": [{
        "note_id": "a" * 24, "creator_id": "owner", "title": "AI 工具入门",
        "body": "已经确认的正文", "detail_read": True,
    }]})
    task_id = client.get("/api/tasks/next", headers=HEADERS).json()["id"]
    following_id = service.queue.enqueue_with_id("search", {
        "creator_owner_id": "owner", "keyword": "合成后续任务",
    })
    receipt = {"task_id": task_id, "status": "ok", "notes": [
        {"note_id": "b" * 24, "creator_id": "owner", "title": "应随冲突批次回滚"},
        {"note_id": "a" * 24, "creator_id": "other-author", "title": "冲突作者"},
    ]}
    response = client.post("/api/tasks/result", json=receipt, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["evidence_rejected"] is True
    row = service.db.conn.execute(
        "SELECT status,completed_at,result_json FROM xhs_tasks WHERE id=?", (task_id,),
    ).fetchone()
    assert row["status"] == "failed"
    assert row["completed_at"] is not None
    assert "作者冲突" in json.loads(row["result_json"])["error"]
    stored = service._rows("creator_posts")
    assert len(stored) == 1
    assert stored[0]["creator_id"] == "owner"
    assert stored[0]["body"] == "已经确认的正文"
    assert client.post(
        "/api/tasks/result", json=receipt, headers=HEADERS,
    ).json()["ignored"] is True
    following = client.get("/api/tasks/next", headers=HEADERS)
    assert following.status_code == 200
    assert following.json()["type"] == "search"
    assert following.json()["id"] == following_id != task_id


def test_transient_ingest_failure_keeps_first_receipt_retryable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    task_id = enqueue_detail(client)
    client.get("/api/tasks/next?capabilities=detail", headers=HEADERS)
    receipt = {"task_id": task_id, "status": "ok", "notes": [{
        "note_id": "a" * 24, "creator_id": "owner", "title": "合成内容",
        "body": "真正的详情正文", "detail_read": True,
    }]}
    service = client.app.state.creator_service

    def disk_unavailable(*args: object, **kwargs: object) -> None:
        raise OSError("synthetic temporary disk failure")

    with monkeypatch.context() as patch:
        patch.setattr(service, "ingest_discovered_notes", disk_unavailable)
        with pytest.raises(OSError, match="synthetic temporary disk failure"):
            client.post("/api/tasks/result", json=receipt, headers=HEADERS)
    row = service.db.conn.execute(
        "SELECT status,result_json FROM xhs_tasks WHERE id=?", (task_id,),
    ).fetchone()
    assert row["status"] == "in_progress"
    assert json.loads(row["result_json"])["notes"][0]["body"] == "真正的详情正文"
    assert service._rows("creator_posts") == []
    retry = client.post("/api/tasks/result", json=receipt, headers=HEADERS)
    assert retry.status_code == 200
    assert retry.json()["ok"] is True
    assert service._rows("creator_posts")[0]["body"] == "真正的详情正文"
