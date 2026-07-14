from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.db import Database
from app.observability import Metrics, configure_logging
from app.services.answers import AnswerService
from app.services.embeddings import LOCAL_MODEL, EmbeddingService
from app.services.meetings import MeetingService
from app.services.retrieval import HybridRetriever
from app.services.transcripts import TranscriptError

ROOT = Path(__file__).parent
ALLOWED_SUFFIXES = {".txt", ".md", ".vtt"}
logger = logging.getLogger("attune.api")


class HistoryItem(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=800)
    history: list[HistoryItem] = Field(default_factory=list, max_length=8)


def create_app(settings: Settings | None = None, seed_demo: bool = True) -> FastAPI:
    settings = settings or get_settings()
    database = Database(settings)
    embeddings = EmbeddingService(settings)
    meetings = MeetingService(database, embeddings)
    retriever = HybridRetriever(database, embeddings, settings.retrieval_limit)
    answers = AnswerService(settings)
    metrics = Metrics()
    static_assets = {
        "index.html": (ROOT / "static" / "index.html").read_bytes(),
        "styles.css": (ROOT / "static" / "styles.css").read_bytes(),
        "app.js": (ROOT / "static" / "app.js").read_bytes(),
    }
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        database.initialize()
        if seed_demo and not meetings.list():
            await _seed_demo(meetings)
        yield

    app = FastAPI(
        title="Attune API",
        description="Grounded meeting intelligence with timestamp citations.",
        version="1.0.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.database = database
    app.state.meetings = meetings

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        started = perf_counter()
        request_id = request.headers.get("X-Request-ID", uuid.uuid4().hex[:12])
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled_request_error", extra={"request_id": request_id})
            raise
        duration_ms = round((perf_counter() - started) * 1000)
        response.headers["X-Request-ID"] = request_id
        response.headers["Server-Timing"] = f"app;dur={duration_ms}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        metrics.observe_request(request.method, request.url.path, response.status_code, duration_ms)
        logger.info(
            "request_complete",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    @app.exception_handler(TranscriptError)
    async def transcript_error(_: Request, exc: TranscriptError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        return {
            "status": "ok" if database.healthcheck() else "degraded",
            "version": "1.0.0",
            "llm": settings.llm_model if settings.ai_enabled else "local-demo",
            "embeddings": settings.embedding_model if settings.ai_enabled else LOCAL_MODEL,
        }

    @app.get("/api/capabilities")
    async def capabilities() -> dict[str, object]:
        return {
            "ai_enabled": settings.ai_enabled,
            "answer_model": settings.llm_model if settings.ai_enabled else "Deterministic synthesis",
            "embedding_model": settings.embedding_model if settings.ai_enabled else LOCAL_MODEL,
            "max_upload_bytes": settings.max_upload_bytes,
            "accepted_files": sorted(ALLOWED_SUFFIXES),
        }

    @app.get("/api/meetings")
    async def list_meetings() -> dict[str, object]:
        return {"items": meetings.list()}

    @app.post("/api/meetings", status_code=201)
    async def upload_meeting(
        file: UploadFile = File(...),
        title: str | None = Form(default=None),
        meeting_date: str | None = Form(default=None),
    ) -> dict[str, object]:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise HTTPException(415, "Use a .txt, .md, or .vtt transcript.")
        content = await file.read(settings.max_upload_bytes + 1)
        if len(content) > settings.max_upload_bytes:
            size_limit = settings.max_upload_bytes // 1_000_000
            raise HTTPException(413, f"Transcript exceeds the {size_limit} MB limit.")
        try:
            raw = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "Transcript must be UTF-8 text.") from exc
        return await meetings.ingest(raw, file.filename or "transcript.txt", title, meeting_date)

    @app.get("/api/meetings/{meeting_id}")
    async def get_meeting(meeting_id: str) -> dict[str, object]:
        try:
            return meetings.get(meeting_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.delete("/api/meetings/{meeting_id}", status_code=204, response_class=Response)
    async def delete_meeting(meeting_id: str) -> Response:
        try:
            meetings.delete(meeting_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return Response(status_code=204)

    @app.get("/api/meetings/{meeting_id}/transcript")
    async def transcript(meeting_id: str) -> dict[str, object]:
        turns = meetings.transcript(meeting_id)
        if not turns:
            raise HTTPException(404, "Meeting not found")
        return {"items": turns}

    @app.get("/api/meetings/{meeting_id}/insights")
    async def insights(meeting_id: str) -> dict[str, object]:
        try:
            return meetings.insights(meeting_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/meetings/{meeting_id}/messages")
    async def list_messages(meeting_id: str) -> dict[str, object]:
        return {"items": meetings.messages(meeting_id)}

    @app.delete("/api/meetings/{meeting_id}/messages", status_code=204, response_class=Response)
    async def clear_messages(meeting_id: str) -> Response:
        meetings.clear_messages(meeting_id)
        return Response(status_code=204)

    @app.post("/api/meetings/{meeting_id}/chat")
    async def chat(meeting_id: str, request: ChatRequest) -> dict[str, object]:
        started = perf_counter()
        try:
            retrieval = await retriever.search(meeting_id, request.question)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        answer, generation_ms, provider = await answers.answer(
            request.question,
            retrieval,
            [item.model_dump() for item in request.history],
        )
        total_ms = round((perf_counter() - started) * 1000)
        sources = [source.as_dict() for source in retrieval.sources]
        meetings.save_message(meeting_id, "user", request.question)
        message_id = meetings.save_message(
            meeting_id,
            "assistant",
            answer,
            sources,
            retrieval.confidence,
            total_ms,
        )
        metrics.observe_chat(retrieval.elapsed_ms, generation_ms)
        return {
            "id": message_id,
            "answer": answer,
            "sources": sources,
            "confidence": retrieval.confidence,
            "timing": {
                "retrieval_ms": retrieval.elapsed_ms,
                "generation_ms": generation_ms,
                "total_ms": total_ms,
            },
            "retrieval_mode": retrieval.mode,
            "provider": provider,
        }

    @app.get("/metrics", response_class=PlainTextResponse)
    async def prometheus_metrics() -> str:
        return metrics.render()

    @app.get("/assets/{filename}", include_in_schema=False)
    async def asset(filename: str) -> Response:
        media_types = {"styles.css": "text/css", "app.js": "text/javascript"}
        if filename not in media_types:
            raise HTTPException(404, "Asset not found")
        return Response(
            static_assets[filename],
            media_type=media_types[filename],
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/", include_in_schema=False)
    async def index() -> Response:
        return Response(static_assets["index.html"], media_type="text/html")

    return app


async def _seed_demo(meetings: MeetingService) -> None:
    samples = [
        ("atlas_launch.txt", "Atlas launch readiness", "2026-07-14"),
        ("growth_review.txt", "Q3 growth review", "2026-07-11"),
        ("research_playback.txt", "Customer research playback", "2026-07-08"),
    ]
    for filename, title, meeting_date in samples:
        raw = (ROOT / "data" / filename).read_text(encoding="utf-8")
        await meetings.ingest(raw, filename, title, meeting_date)


app = create_app()
