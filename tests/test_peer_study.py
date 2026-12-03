"""The model owns the shortlist and the public comparison keeps its order."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fastapi.testclient import TestClient
from test_positioning import save_positioning_report

from rednote_creator import peer_study
from rednote_creator.app import create_app
from rednote_creator.llm import ModelClient, ModelSettings
from rednote_creator.peer_study import EXPLAIN_PROMPT, RANK_PROMPT

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

HEADERS = {"X-RedNoteCreator": "1"}


def note(author: str, *, likes: int = 3) -> dict[str, Any]:
    return {
        "note_id": f"{author}-note", "creator_id": author, "creator_name": author,
        "title": f"个人日常记录 {author}", "published_at": "2025-01-12T00:00:00Z",
        "like_count": likes, "content_type": "image",
        "url": f"https://www.xiaohongshu.com/explore/{author}-note?xsec_token=local-only",
    }


def test_model_ranks_search_receipts_and_explains_the_same_two_accounts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(peer_study, "current_time", lambda: datetime(2025, 1, 20, tzinfo=UTC))
    calls = []

    def generate(
        _model: ModelClient, prompt: str, pack: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        calls.append(prompt)
        assert "xsec_token" not in str(pack)
        if prompt == RANK_PROMPT:
            assert [c["creator_id"] for c in pack["candidates"]] == ["popular", "z", "a"]
            return {"candidates": [{"creator_id": author, "reason": "与个人日记形式相近",
                                    "note_ids": [f"{author}-note"]} for author in ("z", "a")]}, {}
        assert prompt == EXPLAIN_PROMPT
        assert [c["creator_id"] for c in pack["comparisons"]] == ["z"]
        assert {n["likes"] for n in pack["comparisons"][0]["notes"]} == {2, 12, 31}
        return {"explanations": [{
            "creator_id": "z",
            "hypothesis": "日常记录的视角可对照，成因仍需更多证据",
            "note_ids": ["z-note"],
        }]}, {}

    monkeypatch.setattr(ModelClient, "generate", generate)
    app = create_app(tmp_path, task_interval_seconds=0)
    service, research = app.state.creator_service, app.state.research_service
    research.settings.save(ModelSettings(
        provider="ollama", base_url="http://127.0.0.1:11434/v1", model="fixture",
    ))
    with TestClient(app, base_url="http://127.0.0.1:18421") as client:
        service.setup({"creator_id": "own"})
        service.ingest({"posts": [note("own"), note("outside-search")]})
        save_positioning_report(service)
        own_task = client.get("/api/tasks/next", headers=HEADERS).json()
        client.post("/api/tasks/result", headers=HEADERS, json={
            "task_id": own_task["id"], "status": "empty",
        }).raise_for_status()
        response = client.post("/api/creator/peer-study", headers=HEADERS, json={})
        assert response.status_code == 202
        search_task = client.get("/api/tasks/next", headers=HEADERS).json()
        assert search_task["type"] == "search"
        research.peer_study.advance()
        assert calls == []
        client.post("/api/tasks/result", headers=HEADERS, json={
            "task_id": search_task["id"], "status": "ok",
            "notes": [note("popular", likes=1000), note("z"), note("a"), note("own")],
        }).raise_for_status()

        def wait_status(status: str) -> dict[str, Any]:
            for _ in range(100):
                research.peer_study.advance()
                study = client.get("/api/creator/research-state").json()["peer_study"]
                if study["status"] == status:
                    return dict(study)
                time.sleep(0.005)
            raise AssertionError(f"Expected peer study status {status}, got {study}")

        wait_status("collecting")
        for author in ("z", "a"):
            task = client.get("/api/tasks/next", headers=HEADERS).json()
            assert task["type"] == "creator" and task["creator_id"] == author
            notes = [note(author, likes=12)]
            if author == "z":
                notes.extend(note(author, likes=value) | {"note_id": f"z-{value}"}
                             for value in (2, 31))
            client.post("/api/tasks/result", headers=HEADERS, json={
                "task_id": task["id"], "status": "ok", "notes": notes,
            }).raise_for_status()
        study = wait_status("complete")
        assert [p["creator_id"] for p in study["candidates"]] == ["z", "a"]
        assert [p["creator_id"] for p in study["explanations"]] == ["z", "a"]
        assert "对方 3 篇" in study["explanations"][0]["observation"]
        assert "你有 1 篇" in study["explanations"][0]["observation"]
        assert study["explanations"][1]["sources"] == []
        assert "task_ids" not in study
        comparison = client.get("/api/creator/performance").json()["peer_comparison"]
        assert [p["creator_id"] for p in comparison["confirmed"]] == ["z", "a"]
        assert all(row["explanation"] and "examples" not in row for row in comparison["confirmed"])
        client.post("/api/creator/peer-study", headers=HEADERS, json={}).raise_for_status()
        research.peer_study.advance()
        assert calls == [RANK_PROMPT, EXPLAIN_PROMPT]
        service.setup({"creator_id": "other"})
        assert client.get("/api/creator/research-state").json()["peer_study"] == {}
