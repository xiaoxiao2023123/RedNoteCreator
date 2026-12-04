"""Creator routes protected by the standalone server's local browser guards."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from rednote_creator.llm import ModelCatalogRequest, ModelClient, ModelSettingsRequest
from rednote_creator.models import CreatorProfile, Draft, IngestBatch  # noqa: TC001

# FastAPI resolves these request annotations at runtime.
if TYPE_CHECKING:
    from rednote_creator.automation import AutomaticResearch
    from rednote_creator.research import ResearchService
    from rednote_creator.service import CreatorService


class SampleSelection(BaseModel):
    strategy: Literal["representative", "recent"]


class PeerStudyRequest(BaseModel):
    refresh: bool = False
    sample_size: Literal[3, 5] | None = None


def create_router(service: CreatorService, research: ResearchService,
                  automatic: AutomaticResearch | None = None) -> APIRouter:
    """Register creator endpoints behind Host, Origin and write-header validation."""
    router = APIRouter(prefix="/api/creator", tags=["creator"])

    @router.get("/model-settings")
    def model_settings() -> dict[str, Any]:
        return {**research.settings.public(), "automation": research.automation_status()}

    @router.post("/model-settings")
    def save_model(payload: ModelSettingsRequest) -> dict[str, Any]:
        try:
            settings = research.settings.resolve(payload)
            if settings.provider != "ollama" and not settings.api_key.get_secret_value():
                raise ValueError("请填写你自己的 API Key；更换服务商或服务地址后需要重新填写")
            return automatic.configure(settings) if automatic else research.settings.save(settings)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/model-catalog")
    def model_catalog(payload: ModelCatalogRequest) -> dict[str, Any]:
        try:
            return research.settings.catalog(payload)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/model-test")
    def model_test() -> dict[str, Any]:
        try:
            return ModelClient(research.settings.read()).test()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/research-state")
    def research_state() -> dict[str, Any]:
        return research.state()

    @router.post("/research-select")
    def select_sample(payload: SampleSelection) -> dict[str, Any]:
        try:
            return research.select(payload.strategy)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/research-prepare")
    def prepare_research() -> dict[str, Any]:
        try:
            return research.prepare()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/research-run", status_code=202)
    def run_research() -> dict[str, Any]:
        try:
            job = research.start()
            if automatic:
                automatic.attach(job)
            return job
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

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
        return service.discover(manual=True)

    @router.post("/peer-study", status_code=202)
    def run_peer_study(payload: PeerStudyRequest) -> dict[str, Any]:
        try:
            return research.peer_study.start(
                refresh=payload.refresh, sample_size=payload.sample_size,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/draft")
    def draft(payload: Draft) -> dict[str, Any]:
        try:
            return service.draft(payload.title, payload.body)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
