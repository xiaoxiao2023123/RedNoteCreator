"""Creator routes protected by the standalone server's local browser guards."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException

from rednote_creator.models import CreatorProfile, Draft, IngestBatch  # noqa: TC001

# FastAPI resolves these request annotations at runtime.
if TYPE_CHECKING:
    from rednote_creator.service import CreatorService


def create_router(service: CreatorService) -> APIRouter:
    """Register creator endpoints behind Host, Origin and write-header validation."""
    router = APIRouter(prefix="/api/creator", tags=["creator"])

    @router.get("/state")
    def state() -> dict[str, Any]:
        return service.state()

    @router.get("/report")
    def report() -> dict[str, Any]:
        return service.report()

    @router.post("/setup")
    def setup(payload: CreatorProfile) -> dict[str, Any]:
        try:
            return service.setup(payload.model_dump(mode="json"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/ingest")
    def ingest(payload: IngestBatch) -> dict[str, Any]:
        try:
            return service.ingest(payload.model_dump(mode="json"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/discover")
    def discover() -> dict[str, Any]:
        return service.discover(retry_failed=True)

    @router.post("/draft")
    def draft(payload: Draft) -> dict[str, Any]:
        try:
            return service.draft(payload.title, payload.body)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
