"""FastAPI application: thin HTTP layer over the existing services and the agent runtime.

Every endpoint runs inside ``acting_as(<signed-in person>)``, so service-level role
checks (``@requires``) apply to every request. Errors from the
services are mapped to HTTP status codes with their user-safe messages.

Phase 0 runs agents synchronously inside the request (bounded by the run's limits);
Phase 4 moves runs to a background worker.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
import threading
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from agents import deep_research, runtime
from agents.scout import run_scout, start_research
from agents.scout import start_scout as start_scout_in_background
from api.auth import current_request_actor
from api.limits import MULTIPART_ALLOWANCE, BodySizeLimit
from services.budget_service import BudgetRefused
from services.rate_limit_service import RateLimited
from api.discovery import router as discovery_router
from api.insights import router as insights_router
from api.documents import router as documents_router
from api.evidence import router as evidence_router
from api.workspace import router as workspace_router
from integrations.file_store import FileStoreError
from config import get_settings
from core.access import PERMISSIONS, Actor, PermissionDeniedError, acting_as
from core.database import get_schema_status
from core.enums import AgentProposalStatus, PlanReviewStatus
from core.exceptions import (
    AIBudgetExceededError,
    AIConfigurationError,
    AIError,
    AIRateLimitError,
    ConfigurationError,
    ResearchRoomError,
)
from schemas.research import ResearchInput
from core.logging_config import configure_logging, get_logger
from services import brief_service, copilot_service, fulltext_service, llm_service, proposal_service, research_service, source_service, user_service
from services.evidence_service import RuleViolation
from services.research_service import NotFoundError
from services.user_service import AccessNotGranted, NotSignedIn

log = get_logger("api")

API_VERSION = "0.1.0"
PREFIX = "/api/v1"
MAX_ACTIVE_RUNS_PER_PERSON = runtime.MAX_ACTIVE_RUNS_PER_PERSON  # enforced in runtime.create_run
EVENTS_POLL_SECONDS = 1.0
EVENTS_HEARTBEAT_SECONDS = 15.0
EVENTS_MAX_SECONDS = 600  # a run is cut off well before this (Scout: 90 s)
TERMINAL_RUN_STATUSES = {"completed", "failed", "stopped"}


def _is_stale(view: runtime.RunView) -> bool:
    """An active run with no activity for STALE_AFTER was cut off (long runs keep adding steps)."""
    times = [view.created_at, view.started_at, *(s.created_at for s in view.steps[-1:])]
    last = max(t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in times if t is not None)
    return last < datetime.now(timezone.utc) - runtime.STALE_AFTER


_JSON = TypeAdapter(Any)


def _json(data) -> Any:
    """JSON-ready data, encoded exactly as FastAPI encodes responses (Pydantic), so a stream
    and the matching GET agree. ``jsonable_encoder`` wrote UTC times as ``+00:00`` where
    responses write ``Z``, which showed only on PostgreSQL (SQLite times carry no zone)."""
    return _JSON.dump_python(data, mode="json")


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(_json(data))}\n\n"


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Start this process's background worker (Phase 4): it picks up queued agent runs and
    scheduled jobs, and recovers work cut off by a restart. Off when WORKER_ENABLED=false."""
    from agents import jobs

    worker = jobs.dispatcher() if get_settings().worker_enabled else None
    if worker:
        worker.start_poller()
    try:
        yield
    finally:
        if worker:
            worker.stop_poller()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)  # secret masking and JSON logs (SR-01)
    # Interactive docs are for development; production doesn't advertise its endpoints.
    docs = settings.app_env != "production"
    app = FastAPI(title="Research Room API", version=API_VERSION, lifespan=_lifespan,
                  docs_url=f"{PREFIX}/docs" if docs else None, redoc_url=None,
                  openapi_url=f"{PREFIX}/openapi.json" if docs else None)
    # Refuse an oversized request before any body is read or parsed (SR-11). Added
    # before CORS so CORS wraps it and the browser can read the 413 message.
    app.add_middleware(BodySizeLimit, max_bytes=settings.max_upload_mb * 1024 * 1024 + MULTIPART_ALLOWANCE,
                       message=f"The request is larger than the {settings.max_upload_mb} MB upload limit.")
    if settings.api_cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.api_cors_origins),
                           allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])
    _register_errors(app)
    _register_routes(app)
    app.include_router(documents_router)  # Phase 3: documents, evidence, Reader/Analyst, review inbox
    app.include_router(discovery_router)  # Phase 4: Discovery Feed and the nightly trigger
    app.include_router(insights_router)  # Phase 6: search by meaning, AI usage and quality
    app.include_router(workspace_router)  # Phase 5: Writer, Ideation, dossier, Idea Lab, moved pages
    app.include_router(evidence_router)  # Phase 5: claims, verification, sources, citation audit
    return app


# --- Errors -------------------------------------------------------------------------------

ERROR_STATUS: list[tuple[type[Exception], int]] = [
    (NotSignedIn, 401),
    (AccessNotGranted, 403),
    (PermissionDeniedError, 403),
    (NotFoundError, 404),
    (RuleViolation, 422),
    (BudgetRefused, 422),
    (RateLimited, 429),
    (AIBudgetExceededError, 429),
    (AIRateLimitError, 429),
    (AIConfigurationError, 503),
    (ConfigurationError, 503),
    (FileStoreError, 503),
    (AIError, 502),
    (ResearchRoomError, 400),
]


def _register_errors(app: FastAPI) -> None:
    async def handle(request: Request, exc: Exception) -> JSONResponse:
        for cls, status in ERROR_STATUS:
            if isinstance(exc, cls):
                message = getattr(exc, "user_message", None) or "Request failed."
                retry = getattr(exc, "retry_after_seconds", None)
                headers = {"Retry-After": str(retry)} if retry else None
                return JSONResponse({"error": exc.__class__.__name__, "message": message}, status_code=status,
                                    headers=headers)
        return JSONResponse({"error": "InternalError", "message": "Something went wrong."}, status_code=500)

    async def invalid(request: Request, exc: ValidationError) -> JSONResponse:
        """A service rejected its input (e.g. a score outside the rubric): 422 with a readable reason."""
        first = (exc.errors() or [{}])[0]
        where = ".".join(str(p) for p in first.get("loc", ()) if p != "__root__")
        message = first.get("msg", "Invalid input.").removeprefix("Value error, ")
        return JSONResponse({"error": "ValidationError", "message": f"{where}: {message}" if where else message},
                            status_code=422)

    app.add_exception_handler(ResearchRoomError, handle)
    app.add_exception_handler(ValidationError, invalid)


# --- Request bodies -----------------------------------------------------------------------


class PlanDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: PlanReviewStatus = Field(description="accepted or rejected")


class ScoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_proposals: int = Field(default=5, ge=1, le=10)
    wait: bool = Field(default=True, description="false: return at once and follow /agent-runs/{id}/events")


class ResearchRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_proposals: int = Field(default=5, ge=1, le=10)


class ReviewNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=2000)


class CopilotQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # The service trims whitespace and applies the real limits with a readable message.
    message: str = Field(max_length=copilot_service.MAX_MESSAGE_CHARS * 2)


class Me(BaseModel):
    user_id: int | None
    email: str
    display_name: str
    role: str
    permissions: list[str]
    last_login_at: datetime | None
    ai: dict


# --- Routes -------------------------------------------------------------------------------


def _register_routes(app: FastAPI) -> None:
    person = Depends(current_request_actor)

    @app.get(f"{PREFIX}/health", tags=["system"])
    def health() -> dict:
        """Liveness plus whether the database schema is current. No sign-in needed; reveals no config."""
        try:
            status = get_schema_status()
            db = "ok" if status.is_up_to_date else "ahead_of_code" if status.is_ahead else "needs_migration"
        except Exception:
            db = "unavailable"
        return {"status": "ok" if db in ("ok", "ahead_of_code") else "degraded", "database": db, "version": API_VERSION}

    @app.get(f"{PREFIX}/me", tags=["people"], response_model=Me)
    def me(actor: Actor = person) -> Me:
        with acting_as(actor):
            profile = user_service.my_profile()
            ai = llm_service.ai_status()
            return Me(user_id=actor.user_id, email=actor.email, display_name=actor.display_name, role=actor.role,
                      permissions=sorted(p for p in PERMISSIONS if actor.can(p)),
                      last_login_at=profile.last_login_at if profile else None,
                      ai={"state": ai.state, "message": ai.message})

    # Research sessions and plans

    @app.get(f"{PREFIX}/research/sessions", tags=["research"])
    def list_sessions(actor: Actor = person) -> list[dict]:
        with acting_as(actor):
            return [{"id": i, "title": t} for i, t in research_service.session_choices()]

    @app.post(f"{PREFIX}/research/sessions", tags=["research"], status_code=201)
    def create_session(data: ResearchInput, actor: Actor = person) -> research_service.SessionDetail:
        with acting_as(actor):
            return research_service.get_session(research_service.create_session(data))

    @app.get(f"{PREFIX}/research/sessions/{{session_id}}", tags=["research"])
    def get_session(session_id: int, actor: Actor = person) -> dict:
        with acting_as(actor):
            return {"session": research_service.get_session(session_id),
                    "plan": research_service.latest_plan(session_id)}

    @app.post(f"{PREFIX}/research/sessions/{{session_id}}/plan", tags=["research"])
    def generate_plan(session_id: int, actor: Actor = person) -> research_service.PlanView:
        with acting_as(actor):
            return research_service.generate_plan(session_id)

    @app.post(f"{PREFIX}/plans/{{plan_id}}/review", tags=["research"])
    def review_plan(plan_id: int, body: PlanDecision, actor: Actor = person) -> research_service.PlanView:
        if body.decision not in (PlanReviewStatus.ACCEPTED, PlanReviewStatus.REJECTED):
            raise RuleViolation("Decision must be accepted or rejected.")
        with acting_as(actor):
            return research_service.review_plan(plan_id, body.decision)

    # Sources

    @app.get(f"{PREFIX}/sources/search", tags=["sources"])
    def search_sources(q: str = Query(min_length=2, max_length=200), limit: int = Query(10, ge=1, le=25),
                       actor: Actor = person) -> dict:
        with acting_as(actor):
            r = source_service.search(q, limit=limit)
            return {"query": r.query, "total_count": r.total_count, "notices": list(r.notices),
                    "results": list(r.results)}

    @app.get(f"{PREFIX}/research/sessions/{{session_id}}/sources", tags=["sources"])
    def session_sources(session_id: int, actor: Actor = person) -> list[source_service.SessionSourceView]:
        with acting_as(actor):
            research_service.get_session(session_id)
            return source_service.session_sources(session_id)

    @app.post(f"{PREFIX}/research/sessions/{{session_id}}/sources/{{source_id}}/fulltext", tags=["sources"])
    def find_fulltext(session_id: int, source_id: int, actor: Actor = person) -> dict:
        """Look (again) for an open-access full text of this source and attach it as a document.
        Runs in the background; the source's ``fulltext_status`` shows the outcome."""
        with acting_as(actor):
            job_id = fulltext_service.request(session_id, source_id, force=True)
            return {"queued": job_id is not None, "job_id": job_id}

    # Deep research

    @app.post(f"{PREFIX}/research/sessions/{{session_id}}/agents/deep", tags=["agents"])
    def start_deep_research(session_id: int, actor: Actor = person) -> dict:
        """One click: plan, find sources, fetch full texts, read them and write a cited brief, in
        the background. Follow it with ``GET /agent-runs/{id}/events``."""
        with acting_as(actor):
            if runtime.count_active_runs(actor.user_id) >= MAX_ACTIVE_RUNS_PER_PERSON:
                raise RuleViolation("You already have an agent running. Wait for it to finish or stop it.")
            return {"run": runtime.get_run(deep_research.start(session_id))}

    @app.get(f"{PREFIX}/research/sessions/{{session_id}}/briefs", tags=["agents"])
    def research_briefs(session_id: int, actor: Actor = person) -> list[brief_service.BriefView]:
        with acting_as(actor):
            research_service.get_session(session_id)
            return brief_service.briefs(session_id)

    # Agents

    @app.post(f"{PREFIX}/research/sessions/{{session_id}}/agents/scout", tags=["agents"])
    def start_scout(session_id: int, body: ScoutRequest | None = None, actor: Actor = person) -> dict:
        """Run the Scout and return its run (timeline) and the proposals it made.

        With ``wait: false`` the run continues in the background and this returns at once with
        the queued run; follow it with ``GET /agent-runs/{id}/events``.
        """
        body = body or ScoutRequest()
        with acting_as(actor):
            if runtime.count_active_runs(actor.user_id) >= MAX_ACTIVE_RUNS_PER_PERSON:
                raise RuleViolation("You already have an agent running. Wait for it to finish or stop it.")
            if not body.wait:
                run_id = start_scout_in_background(session_id, max_proposals=body.max_proposals)
                return {"run": runtime.get_run(run_id), "proposals": []}
            result = run_scout(session_id, max_proposals=body.max_proposals)
            return {"run": runtime.get_run(result.run_id),
                    "proposals": proposal_service.list_proposals(run_id=result.run_id)}

    @app.post(f"{PREFIX}/research/sessions/{{session_id}}/agents/research", tags=["agents"])
    def run_research(session_id: int, body: ResearchRunRequest | None = None, actor: Actor = person) -> dict:
        """One click: draft a plan if there is no usable one, then run the Scout. Always in the
        background; follow it with ``GET /agent-runs/{id}/events``."""
        body = body or ResearchRunRequest()
        with acting_as(actor):
            if runtime.count_active_runs(actor.user_id) >= MAX_ACTIVE_RUNS_PER_PERSON:
                raise RuleViolation("You already have an agent running. Wait for it to finish or stop it.")
            run_id = start_research(session_id, max_proposals=body.max_proposals)
            return {"run": runtime.get_run(run_id)}

    @app.get(f"{PREFIX}/agent-runs", tags=["agents"])
    def list_runs(session_id: int | None = None, actor: Actor = person) -> list[runtime.RunView]:
        with acting_as(actor):
            return runtime.list_runs(research_session_id=session_id)

    @app.get(f"{PREFIX}/agent-runs/{{run_id}}", tags=["agents"])
    def get_run(run_id: int, actor: Actor = person) -> runtime.RunView:
        with acting_as(actor):
            return runtime.get_run(run_id)

    @app.get(f"{PREFIX}/agent-runs/{{run_id}}/events", tags=["agents"])
    async def run_events(run_id: int, request: Request, actor: Actor = person) -> StreamingResponse:
        """Live progress as server-sent events: ``run`` (status and counters), ``step`` (each new
        timeline step, in order), then ``done`` when the run has ended. Closes after ``done``."""

        def snapshot() -> runtime.RunView:
            with acting_as(actor):
                return runtime.get_run(run_id)

        first = await run_in_threadpool(snapshot)  # raises NotFound before the stream starts

        async def stream():
            view, sent_seq, last_run, idle = first, 0, None, 0.0
            deadline = time.monotonic() + EVENTS_MAX_SECONDS
            while True:
                for step in view.steps:
                    if step.seq > sent_seq:
                        sent_seq = step.seq
                        yield _sse("step", step)
                run_part = {k: v for k, v in _json(view).items() if k != "steps"}
                if run_part != last_run:
                    last_run = run_part
                    yield _sse("run", run_part)
                    idle = 0.0
                if view.status in TERMINAL_RUN_STATUSES:
                    yield _sse("done", {"status": view.status})
                    return
                if _is_stale(view):  # cut off by a restart; it will never finish
                    yield _sse("done", {"status": view.status, "stale": True})
                    return
                if time.monotonic() > deadline or await request.is_disconnected():
                    return
                await asyncio.sleep(EVENTS_POLL_SECONDS)
                idle += EVENTS_POLL_SECONDS
                if idle >= EVENTS_HEARTBEAT_SECONDS:  # keeps proxies from closing a quiet stream
                    idle = 0.0
                    yield ": keep-alive\n\n"
                view = await run_in_threadpool(snapshot)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post(f"{PREFIX}/agent-runs/{{run_id}}/stop", tags=["agents"])
    def stop_run(run_id: int, actor: Actor = person) -> dict:
        with acting_as(actor):
            return {"run_id": run_id, "status": runtime.request_stop(run_id)}

    # Copilot (Phase 2)

    @app.get(f"{PREFIX}/research/sessions/{{session_id}}/copilot", tags=["copilot"])
    def copilot_conversation(session_id: int, actor: Actor = person) -> dict:
        """The signed-in person's own Copilot conversation for this session, and how many
        evidence records and claims the Copilot can draw on."""
        with acting_as(actor):
            research_service.get_session(session_id)
            return {"corpus": copilot_service.corpus(session_id),
                    "messages": copilot_service.conversation(session_id)}

    @app.post(f"{PREFIX}/research/sessions/{{session_id}}/copilot/messages", tags=["copilot"])
    async def ask_copilot(session_id: int, body: CopilotQuestion, actor: Actor = person) -> StreamingResponse:
        """Ask the Copilot a question; the answer streams as server-sent events:
        ``question``, ``retrieval`` (the records it may cite), one ``sentence`` per checked
        sentence, then ``done`` (the stored answer) or ``error``. Only sentences that cite stored
        records, or say "not found", are ever sent.

        Problems found before answering (no permission, unknown session, AI unavailable, an
        answer already running) are ordinary HTTP errors. Once started, the answer runs to the
        end and is stored even if the connection drops."""

        def prepare() -> copilot_service.Prepared:
            with acting_as(actor):
                return copilot_service.begin(session_id, body.message)

        prepared = await run_in_threadpool(prepare)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def send(item) -> None:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, item)
            except RuntimeError:  # the event loop is gone (shutdown); the answer is still stored
                pass

        def produce() -> None:
            # Its own thread, acting as the person throughout: the actor is a context variable,
            # which would not survive a threadpool hop per chunk.
            with acting_as(actor):
                try:
                    for event in copilot_service.answer(prepared):
                        send(event)
                except ResearchRoomError as exc:
                    send(("error", {"message": exc.user_message}))
                except Exception:
                    log.exception("copilot answer crashed (session %s)", session_id)
                    send(("error", {"message": "The Copilot hit an internal error."}))
                finally:
                    send(None)

        threading.Thread(target=produce, name=f"copilot-{session_id}", daemon=True).start()

        async def stream():
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=EVENTS_HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:  # the model may think (or wait on a rate limit) first
                    yield ": keep-alive\n\n"
                    continue
                if item is None:
                    return
                yield _sse(*item)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # Proposals (review inbox)

    @app.get(f"{PREFIX}/research/sessions/{{session_id}}/proposals", tags=["proposals"])
    def list_proposals(session_id: int, status: AgentProposalStatus | None = None,
                       actor: Actor = person) -> list[proposal_service.ProposalView]:
        with acting_as(actor):
            research_service.get_session(session_id)
            return proposal_service.list_proposals(research_session_id=session_id, status=status)

    @app.post(f"{PREFIX}/proposals/{{proposal_id}}/approve", tags=["proposals"])
    def approve(proposal_id: int, body: ReviewNote | None = None, actor: Actor = person) -> proposal_service.ProposalView:
        with acting_as(actor):
            return proposal_service.approve(proposal_id, (body or ReviewNote()).note)

    @app.post(f"{PREFIX}/proposals/{{proposal_id}}/reject", tags=["proposals"])
    def reject(proposal_id: int, body: ReviewNote | None = None, actor: Actor = person) -> proposal_service.ProposalView:
        with acting_as(actor):
            return proposal_service.reject(proposal_id, (body or ReviewNote()).note)


app = create_app()
