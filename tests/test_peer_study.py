"""The model owns the shortlist and the public comparison keeps its order."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from test_positioning import save_positioning_report

from rednote_creator import peer_study
from rednote_creator.app import create_app
from rednote_creator.llm import ModelClient, ModelSettings
from rednote_creator.peer_study import EXPLAIN_PROMPT, RANK_PROMPT, REVIEW_PROMPT, PeerStudy

if TYPE_CHECKING:
    from pathlib import Path

HEADERS = {"X-RedNoteCreator": "1"}


def note(author: str, *, likes: int = 3) -> dict[str, Any]:
    return {
        "note_id": f"{author}-note", "creator_id": author, "creator_name": author,
        "title": f"个人日常记录 {author}", "published_at": "2025-01-12T00:00:00Z",
        "like_count": likes, "content_type": "image",
        "url": f"https://www.xiaohongshu.com/explore/{author}-note?xsec_token=local-only",
    }


def test_body_review_displays_four_but_profiles_and_metrics_follow_top_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(peer_study, "current_time", lambda: datetime(2025, 1, 20, tzinfo=UTC))
    calls = []
    prospects = ("z", "a", "b", "c", "d")
    final_order = ("z", "a", "c", "b")
    quote = "我把线上问题拆成两个小实验"

    def generate(
        _model: ModelClient, prompt: str, pack: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        calls.append(prompt)
        assert "xsec_token" not in str(pack)
        if prompt == RANK_PROMPT:
            assert [c["creator_id"] for c in pack["candidates"]] == ["popular", *prospects]
            return {"candidates": [{"creator_id": author, "reason": "与个人日记形式相近",
                                    "note_ids": [f"{author}-note"]} for author in prospects]}, {}
        if prompt == REVIEW_PROMPT:
            assert [c["creator_id"] for c in pack["candidates"]] == ["z", "a", "b", "c"]
            assert all(quote in c["notes"][0]["body"] for c in pack["candidates"])
            evidence = {c["creator_id"]: c["notes"][0]["quotes"][0]["evidence_id"]
                        for c in pack["candidates"]}
            return {"candidates": [{"reason": "正文记录了亲历实验",
                                    "evidence_id": evidence[author], "quote": "模型另写的引文"}
                                   for author in final_order], "commentary": "额外说明"}, {}
        assert prompt == EXPLAIN_PROMPT
        assert [c["creator_id"] for c in pack["comparisons"]] == ["z"]
        notes = pack["comparisons"][0]["notes"]
        assert {n["likes"] for n in notes} == {2, 12, 31}
        assert {n["likes"] for n in notes if n["body"]} == {12}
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
            "notes": [note("popular", likes=1000), *(note(p) for p in prospects), note("own")],
        }).raise_for_status()

        def wait_status(status: str) -> dict[str, Any]:
            for _ in range(100):
                research.peer_study.advance()
                study = client.get("/api/creator/research-state").json()["peer_study"]
                if study["status"] == status:
                    return dict(study)
                time.sleep(0.005)
            raise AssertionError(f"Expected peer study status {status}, got {study}")

        waiting = wait_status("reading")
        assert waiting["candidates"] == []
        research.peer_study.advance()
        for author in prospects:
            task = client.get("/api/tasks/next?capabilities=detail", headers=HEADERS).json()
            assert task["type"] == "detail" and task["creator_id"] == author
            result = {
                "status": "ok", "notes": [note(author) | {"body": quote, "detail_read": True}],
            } if author != "d" else {"status": "empty", "notes": []}
            client.post("/api/tasks/result", headers=HEADERS, json={
                "task_id": task["id"], **result,
            }).raise_for_status()

        ranked = wait_status("collecting")
        assert [p["creator_id"] for p in ranked["candidates"]] == list(final_order)
        for author in ("z", "a"):
            task = client.get("/api/tasks/next", headers=HEADERS).json()
            assert task["type"] == "creator" and task["creator_id"] == author
            notes = [note(author, likes=12)]
            if author == "z":
                notes.extend(note(author, likes=value) | {
                    "note_id": f"z-{value}", "body": "从列表得到的未核对摘要",
                }
                             for value in (2, 31))
            client.post("/api/tasks/result", headers=HEADERS, json={
                "task_id": task["id"], "status": "ok", "notes": notes,
            }).raise_for_status()
        study = wait_status("complete")
        assert [p["creator_id"] for p in study["candidates"]] == list(final_order)
        assert all(p["sources"][0]["quote"] == quote for p in study["candidates"])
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
        assert calls == [RANK_PROMPT, REVIEW_PROMPT, EXPLAIN_PROMPT]
        service.setup({"creator_id": "other"})
        assert client.get("/api/creator/research-state").json()["peer_study"] == {}


def test_review_resolves_author_and_verbatim_excerpt_and_skips_invalid_choices() -> None:
    pack = {"candidates": [{"creator_id": "candidate", "notes": [{
        "note_id": "candidate-note",
        "quotes": [{"evidence_id": "E1", "text": "真实发表的原文在此。"}],
    }]}]}
    invalid = {"reason": "无对应原文", "evidence_id": "E2"}
    valid = {"creator_id": "another", "reason": "找到原文", "evidence_id": "E1"}
    accounts = [{"creator_id": "candidate"}]
    posts = {"candidate-note": note("candidate")}
    result = PeerStudy._reviewed({"candidates": [invalid, valid, valid]}, pack, posts, accounts)
    assert len(result) == 1
    assert result[0]["creator_id"] == "candidate"
    assert result[0]["sources"][0]["quote"] == "真实发表的原文在此。"
    with pytest.raises(ValueError):
        PeerStudy._reviewed({"candidates": [invalid]}, pack, posts, accounts)
