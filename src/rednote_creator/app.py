"""Loopback-only HTTP application with browser origin and mutation guards."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from rednote_creator import __version__
from rednote_creator.api import create_router
from rednote_creator.automation import AutomaticResearch
from rednote_creator.cli import default_data_dir
from rednote_creator.database import Database
from rednote_creator.llm import SettingsStore
from rednote_creator.models import CreatorPost
from rednote_creator.performance_api import create_performance_router
from rednote_creator.research import ResearchService
from rednote_creator.service import CreatorService

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class TaskResult(BaseModel):
    task_id: str = Field(min_length=1, max_length=100)
    status: Literal["ok", "empty", "failed", "rate_limited"]
    notes: list[CreatorPost] = Field(default_factory=list, max_length=300)
    error: str = Field(default="", max_length=2000)


def _valid_origin(origin: str, request: Request) -> bool:
    if re.fullmatch(r"chrome-extension://[a-p]{32}", origin):
        return True
    try:
        parsed = urlsplit(origin)
        return (
            parsed.scheme == request.url.scheme
            and parsed.hostname == request.url.hostname
            and parsed.port == request.url.port
            and parsed.hostname in LOCAL_HOSTS
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
            and parsed.path in {"", "/"}
        )
    except ValueError:
        return False


def create_app(data_dir: str | Path | None = None, *, task_interval_seconds: int = 60) -> FastAPI:
    """Create a self-contained server; dependencies and data never come from another app."""
    directory = Path(data_dir).expanduser() if data_dir is not None else default_data_dir()
    database = Database(directory / "creator.db")
    database.initialize()
    service = CreatorService(database)
    service.queue.interval_seconds = max(0, task_interval_seconds)
    research = ResearchService(service, SettingsStore(directory / "model.json"))
    automatic = AutomaticResearch(research)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        automatic.start()
        yield
        automatic.close()
        research.close()
        database.close()

    app = FastAPI(title="RedNoteCreator", version=__version__, lifespan=lifespan)
    app.state.database = database
    app.state.creator_service = service
    app.state.research_service = research
    app.state.automatic_research = automatic
    collector_status: dict[str, Any] = {
        "last_seen_at": None, "supports_detail": False, "supports_performance": False,
    }

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Pydantic's default response can echo a submitted API key on validation errors.
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": error["loc"], "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()
        ]})

    @app.middleware("http")
    async def browser_guard(request: Request, call_next: Any) -> Response:
        if request.url.hostname not in LOCAL_HOSTS:
            return JSONResponse({"detail": "Loopback Host required"}, status_code=403)
        origin = request.headers.get("origin", "")
        if origin and not _valid_origin(origin, request):
            return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
        cors = {"Access-Control-Allow-Origin": origin, "Vary": "Origin"} if origin else {}
        if request.method == "OPTIONS":
            requested = {
                value.strip().lower()
                for value in request.headers.get("access-control-request-headers", "").split(",")
                if value.strip()
            }
            if (
                not origin
                or request.headers.get("access-control-request-method") not in {"GET", "POST"}
                or not requested.issubset({"content-type", "x-rednotecreator"})
            ):
                return JSONResponse({"detail": "Preflight not allowed"}, status_code=403)
            return Response(
                status_code=204,
                headers={
                    **cors,
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type, X-RedNoteCreator",
                },
            )
        mutates = request.method not in {"GET", "HEAD"} or request.url.path == "/api/tasks/next"
        if mutates and request.headers.get("x-rednotecreator") != "1":
            return JSONResponse(
                {"detail": "X-RedNoteCreator: 1 required"}, status_code=403, headers=cors
            )
        response: Response = await call_next(request)
        response.headers.update(cors)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        # Updated HTML and modules must be revalidated together after a local upgrade.
        response.headers["Cache-Control"] = (
            "no-store" if request.url.path.startswith("/api/") else "no-cache"
        )
        return response

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"name": "RedNoteCreator", "version": __version__, "status": "ok",
                "collector": dict(collector_status)}

    app.include_router(create_router(service, research, automatic))
    app.include_router(create_performance_router(service))

    @app.get("/api/tasks/next")
    def next_task(capabilities: str = "") -> Response:
        supported = set(capabilities.split(","))
        collector_status.update(last_seen_at=datetime.now(UTC).isoformat(),
                                supports_detail="detail" in supported,
                                supports_performance="performance" in supported)
        owner_id = (service.owner() or {}).get("creator_id", "")
        task = service.queue.next_pending(owner_id, allow_detail="detail" in supported)
        if task is None:
            # Precise pacing delays should not be rounded up, but an idle queue
            # must not tell the extension to poll every second indefinitely.
            return Response(
                status_code=204, headers={"Retry-After": str(service.queue.delay() or 60)}
            )
        return JSONResponse(task)

    @app.post("/api/tasks/result")
    def task_result(payload: TaskResult) -> dict[str, Any]:
        owner_id = (service.owner() or {}).get("creator_id", "")
        try:
            canonical, ignored = service.queue.stage_result(
                payload.model_dump(mode="json"), owner_id
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if ignored:
            return {"ok": True, "ignored": True}
        if canonical["status"] == "ok":
            try:
                service.ingest_discovered_notes(canonical.get("notes", []))
            except ValueError:
                service.queue.reject_evidence(payload.task_id)
                return {"ok": True, "ignored": False, "evidence_rejected": True}
        service.queue.complete(payload.task_id, canonical["status"])
        return {"ok": True, "ignored": False}

    web = Path(__file__).parent / "web"
    if web.is_dir():
        app.mount("/", StaticFiles(directory=web, html=True), name="workspace")
    return app
