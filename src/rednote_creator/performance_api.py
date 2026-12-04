"""Guarded routes for dashboard evidence and daily local collection."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException

from rednote_creator.peer_comparison import DEFAULT_RECENT_COUNT, build_peer_comparison
from rednote_creator.peer_study import current_study
from rednote_creator.performance import PerformanceService
from rednote_creator.performance_models import (
    OwnerInput,
    SettingsInput,
    SnapshotBatch,
    SyncResult,
    TopicInput,
)
from rednote_creator.positioning import build_core_positioning

if TYPE_CHECKING:
    from rednote_creator.service import CreatorService


def create_performance_router(service: CreatorService) -> APIRouter:
    performance = PerformanceService(service)
    router = APIRouter(prefix="/api/creator", tags=["performance"])

    @router.get("/performance")
    def report(period_start: date | None = None, period_end: date | None = None) -> dict[str, Any]:
        if (period_start is None) != (period_end is None) or (
            period_start and period_end and period_start > period_end
        ):
            raise HTTPException(422, "请选择完整且起止顺序正确的分析时段")
        if period_start and period_end and (
            period_start.toordinal() <= (period_end - period_start).days + 1
        ):
            raise HTTPException(422, "分析时段过大，无法确定上一等长周期")
        # Keep account, sync status and peer evidence in one read snapshot during switches.
        with service.db.conn:
            service.db.conn.execute("BEGIN")
            data = performance.report(period_start, period_end)
            study = current_study(service, build_core_positioning(service))
            data["peer_comparison"] = build_peer_comparison(
                service, owner_id=data["owner_id"] or "",
                shortlist=study.get("candidates", []),
                recent_count=study.get("sample_size", DEFAULT_RECENT_COUNT),
            )
            comparison = data["peer_comparison"]
            comparison["study_status"] = study.get("status")
            comparison["study_message"] = study.get("message") or ""
            explanation = {item["creator_id"]: item for item in study.get("explanations", [])}
            for peer in comparison["confirmed"]:
                result = explanation.get(peer["creator_id"])
                peer["explanation"] = (
                    result if result and result.get("sample_key") == peer["sample_key"] else None
                )
                peer["samples"] = {
                    key: [{
                        "note_id": post["note_id"], "title": post["title"], "url": post["url"],
                        "published_at": post["published_at"], "likes": post.get("like_count"),
                        "body_status": ("unread" if not post.get("detail_read") else
                                        "read" if str(post.get("body") or "").strip() else "empty"),
                    } for post in posts]
                    for key, posts in peer.pop("sample_posts").items()
                }
                peer.pop("sample_key")
            return data

    @router.get("/performance-sync")
    def sync() -> dict[str, Any]:
        return performance.sync_status()

    @router.post("/performance-snapshots")
    def snapshots(payload: SnapshotBatch) -> dict[str, Any]:
        try:
            return performance.ingest(payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/performance-settings")
    def settings(payload: SettingsInput) -> dict[str, Any]:
        try:
            return performance.settings(payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/performance-request-sync")
    def request_sync(payload: OwnerInput) -> dict[str, Any]:
        try:
            return performance.request_sync(payload.owner_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/performance-sync-result")
    def result(payload: SyncResult) -> dict[str, Any]:
        try:
            return performance.sync_result(payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/performance-topic")
    def topic(payload: TopicInput) -> dict[str, Any]:
        try:
            return performance.set_topic(payload.note_id, payload.topic, payload.owner_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
