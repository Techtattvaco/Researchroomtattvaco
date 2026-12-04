"""HTTP API for the workspace pages and the Phase 5 agents (AI-native Phase 5).

Writer and Ideation runs; the dossier; the Idea Lab; projects; team and access; the audit
trail; administration; the dashboard; and the knowledge library. Registered by
``api.main.create_app``; errors map to statuses there.

Every endpoint runs as the signed-in person (``acting_as``), so the service-layer permission
checks apply. Nothing here decides permissions itself.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from agents import runtime
from agents.ideation import start_ideation
from agents.writer import start_writer
from api.auth import current_request_actor
from core.access import Actor, acting_as
from core.enums import CreativeStatus, MemberRole, ProjectStatus
from schemas.research import ProjectInput
from services import budget_service
from services import (dossier_service, idea_service, library_service, llm_service, project_service, registry_service,
                      research_service, user_service, workspace_service)
from services.evidence_service import RuleViolation

PREFIX = "/api/v1"
router = APIRouter(prefix=PREFIX)
person = Depends(current_request_actor)


def _one_run_at_a_time(actor: Actor) -> None:
    from api.main import MAX_ACTIVE_RUNS_PER_PERSON  # api.main imports this module

    if runtime.count_active_runs(actor.user_id) >= MAX_ACTIVE_RUNS_PER_PERSON:
        raise RuleViolation("You already have an agent running. Wait for it to finish or stop it.")


# --- Request bodies -----------------------------------------------------------------------------


class IdeationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formats: list[str] = Field(default_factory=list, max_length=7)


class SaveDossier(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_summary: str | None = Field(default=None, max_length=1000)


class IdeaStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: CreativeStatus
    note: str | None = Field(default=None, max_length=2000)


class AssignSession(BaseModel):
    model_config = ConfigDict(extra="forbid")
    research_session_id: int
    project_id: int | None


class ProjectStatusBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ProjectStatus


class NewUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    display_name: str = Field(min_length=1, max_length=200)
    role: MemberRole


class RoleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: MemberRole


class ActiveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool


# --- Writer and dossier -------------------------------------------------------------------------


@router.post("/research/sessions/{session_id}/agents/writer", tags=["agents"])
def run_writer(session_id: int, actor: Actor = person) -> dict:
    """Start the Writer in the background; follow it with GET /agent-runs/{id}/events."""
    with acting_as(actor):
        _one_run_at_a_time(actor)
        return {"run": runtime.get_run(start_writer(session_id))}


@router.get("/research/sessions/{session_id}/dossier/preview", tags=["dossier"])
def dossier_preview(session_id: int, actor: Actor = person) -> dict:
    """The dossier as it would be saved now (Markdown), with the session's saved versions."""
    with acting_as(actor):
        return {"markdown": dossier_service.build_markdown(session_id),
                "versions": dossier_service.session_dossiers(session_id)}


@router.post("/research/sessions/{session_id}/dossier", tags=["dossier"], status_code=201)
def save_dossier(session_id: int, body: SaveDossier | None = None, actor: Actor = person):
    with acting_as(actor):
        return dossier_service.save_dossier(session_id, (body or SaveDossier()).change_summary)


@router.get("/dossiers/{dossier_id}", tags=["dossier"])
def get_dossier(dossier_id: int, actor: Actor = person) -> dict:
    with acting_as(actor):
        record = dossier_service.get_dossier(dossier_id)
        previous, diff = dossier_service.compare_with_previous(dossier_id)
        return {"dossier": record, "previous_version": previous, "diff": diff}


@router.get("/dossiers/{dossier_id}/markdown", tags=["dossier"])
def download_dossier(dossier_id: int, actor: Actor = person) -> Response:
    with acting_as(actor):
        record = dossier_service.get_dossier(dossier_id)
    name = "".join(ch if ch.isalnum() else "-" for ch in record.title.lower()).strip("-")[:80] or "dossier"
    return Response(record.content, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}-v{record.version}.md"'})


# --- Idea Lab -----------------------------------------------------------------------------------


@router.post("/research/sessions/{session_id}/agents/ideation", tags=["agents"])
def run_ideation(session_id: int, body: IdeationRequest | None = None, actor: Actor = person) -> dict:
    with acting_as(actor):
        _one_run_at_a_time(actor)
        return {"run": runtime.get_run(start_ideation(session_id, formats=(body or IdeationRequest()).formats or None))}


@router.get("/research/sessions/{session_id}/ideas", tags=["ideas"])
def session_ideas(session_id: int, actor: Actor = person) -> dict:
    with acting_as(actor):
        research_service.get_session(session_id)
        claims = idea_service.eligible_claims(session_id)
        return {"ideas": idea_service.session_ideas(session_id),
                "supported_claims": sum(1 for c in claims if c.status == "supported"),
                "formats": idea_service.FORMATS}


@router.post("/ideas/{idea_id}/status", tags=["ideas"])
def set_idea_status(idea_id: int, body: IdeaStatus, actor: Actor = person):
    with acting_as(actor):
        idea_service.set_creative_status(idea_id, body.status, body.note)
        return idea_service.idea_detail(idea_id)


# --- Projects ----------------------------------------------------------------------------------


@router.get("/projects", tags=["projects"])
def list_projects(actor: Actor = person) -> list[dict]:
    with acting_as(actor):
        return [{"id": i, "title": t, "status": s} for i, t, s in project_service.all_projects()]


@router.post("/projects", tags=["projects"], status_code=201)
def create_project(body: ProjectInput, actor: Actor = person):
    with acting_as(actor):
        return project_service.project_detail(project_service.create_project(body))


@router.get("/projects/{project_id}", tags=["projects"])
def get_project(project_id: int, actor: Actor = person):
    with acting_as(actor):
        return project_service.project_detail(project_id)


@router.post("/projects/{project_id}/status", tags=["projects"])
def set_project_status(project_id: int, body: ProjectStatusBody, actor: Actor = person):
    with acting_as(actor):
        project_service.set_project_status(project_id, body.status)
        return project_service.project_detail(project_id)


@router.post("/projects/assign", tags=["projects"])
def assign_session(body: AssignSession, actor: Actor = person) -> dict:
    with acting_as(actor):
        project_service.assign_session(body.research_session_id, body.project_id)
        return {"ok": True}


# --- Team and access, audit ------------------------------------------------------------------


@router.get("/users", tags=["team"])
def list_users(actor: Actor = person):
    with acting_as(actor):
        return user_service.list_users()


@router.post("/users", tags=["team"], status_code=201)
def add_user(body: NewUser, actor: Actor = person) -> dict:
    with acting_as(actor):
        return {"id": user_service.add_user(body.email, body.display_name, body.role)}


@router.post("/users/{user_id}/role", tags=["team"])
def change_role(user_id: int, body: RoleBody, actor: Actor = person) -> dict:
    with acting_as(actor):
        user_service.change_role(user_id, body.role)
        return {"ok": True}


@router.post("/users/{user_id}/active", tags=["team"])
def set_active(user_id: int, body: ActiveBody, actor: Actor = person) -> dict:
    with acting_as(actor):
        user_service.set_active(user_id, body.active)
        return {"ok": True}


class AIShareBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    share: float | None = Field(None, ge=0.05, le=1.0)  # None returns the person to the default share
    reason: str = Field(min_length=3, max_length=500)
    expires_at: datetime | None = None


@router.get("/users/{user_id}/ai-share", tags=["team"])
def get_ai_share(user_id: int, actor: Actor = person) -> budget_service.ShareView:
    """A person's share of the daily AI budget (owners only, §C8.2)."""
    with acting_as(actor):
        return budget_service.get_share(user_id)


@router.post("/users/{user_id}/ai-share", tags=["team"])
def set_ai_share(user_id: int, body: AIShareBody, actor: Actor = person) -> budget_service.ShareView:
    """Set (or, with no share, clear) a person's share, with a reason and an optional expiry. Audited."""
    with acting_as(actor):
        if body.share is None:
            budget_service.clear_share(user_id, body.reason)
            return budget_service.get_share(user_id)
        return budget_service.set_share(user_id, body.share, body.reason, body.expires_at)


@router.get("/audit", tags=["team"])
def audit(limit: int = Query(200, ge=1, le=1000), action: str | None = Query(None, max_length=100),
          actor: Actor = person):
    with acting_as(actor):
        return user_service.audit_entries(limit=limit, action_prefix=action)


# --- Administration -----------------------------------------------------------------------------


@router.get("/admin/overview", tags=["admin"])
def admin_overview(actor: Actor = person) -> dict:
    with acting_as(actor):
        tokens, cost = llm_service.today_usage()
        return {"health": workspace_service.admin_system_health(), "checks": workspace_service.health_checks(),
                "usage": llm_service.usage_summary(), "today": {"tokens": tokens, "cost_usd": cost},
                "recent": llm_service.recent_usage(30), "providers": registry_service.registry_entries()}


@router.post("/admin/ai-test", tags=["admin"])
def ai_connection_test(actor: Actor = person) -> dict:
    with acting_as(actor):
        run = llm_service.check_connection()
        return {"ok": True, "model": run.model, "latency_ms": run.latency_ms,
                "tokens": run.usage.total_tokens}


# --- Dashboard and library ----------------------------------------------------------------------


@router.get("/dashboard", tags=["workspace"])
def dashboard(actor: Actor = person) -> dict:
    with acting_as(actor):
        return {"overview": workspace_service.get_workspace_overview(), "library": library_service.library_counts(),
                "recent_dossiers": library_service.list_dossiers()[:5]}


@router.get("/library", tags=["workspace"])
def library(actor: Actor = person) -> dict:
    with acting_as(actor):
        return {"counts": library_service.library_counts(), "dossiers": library_service.list_dossiers(),
                "sources": library_service.list_sources()[:500], "claims": library_service.list_claims()[:500],
                "ideas": library_service.list_ideas()[:300], "projects": project_service.all_projects()}

