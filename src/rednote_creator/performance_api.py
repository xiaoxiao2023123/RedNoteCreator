"""Guarded routes for dashboard evidence and daily local collection."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException

from rednote_creator.peer_comparison import build_peer_comparison
from rednote_creator.performance import PerformanceService
from rednote_creator.performance_models import (
    OwnerInput,
    SettingsInput,
    SnapshotBatch,
    SyncResult,
    TopicInput,
)

if TYPE_CHECKING:
    from rednote_creator.service import CreatorService


def create_performance_router(service: CreatorService) -> APIRouter:
    performance = PerformanceService(service)
    router = APIRouter(prefix="/api/creator", tags=["performance"])

    @router.get("/performance")
    def report() -> dict[str, Any]:
        # Keep account, sync status and peer evidence in one read snapshot during switches.
        with service.db.conn:
            service.db.conn.execute("BEGIN")
            data = performance.report()
            data["peer_comparison"] = build_peer_comparison(
                service, owner_id=data["owner_id"] or ""
            )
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
