"""HTTP API for documents, evidence, claims, the Reader and Analyst agents, and the review inbox
(AI-native Phase 3). Registered by ``api.main.create_app``; errors map to statuses there.

Every endpoint runs as the signed-in person (``acting_as``), so the service-layer permission
checks apply exactly as in the Streamlit app.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response

from agents import runtime
from agents.analyst import start_analyst
from agents.reader import start_reader
from api.auth import current_request_actor
from config import get_settings
from core.access import Actor, acting_as
from core.enums import AgentProposalKind, AgentProposalStatus
from services import document_service, evidence_service, proposal_service, research_service
from services.evidence_service import RuleViolation

PREFIX = "/api/v1"
router = APIRouter(prefix=PREFIX)
person = Depends(current_request_actor)


def _one_run_at_a_time(actor: Actor) -> None:
    from api.main import MAX_ACTIVE_RUNS_PER_PERSON  # api.main imports this module

    if runtime.count_active_runs(actor.user_id) >= MAX_ACTIVE_RUNS_PER_PERSON:
        raise RuleViolation("You already have an agent running. Wait for it to finish or stop it.")


# --- Documents -----------------------------------------------------------------------------------


@router.get("/research/sessions/{session_id}/documents", tags=["documents"])
def list_documents(session_id: int, actor: Actor = person) -> list[document_service.DocumentItem]:
    with acting_as(actor):
        research_service.get_session(session_id)
        return document_service.session_documents(session_id)


@router.post("/research/sessions/{session_id}/documents", tags=["documents"], status_code=201)
def upload_document(session_id: int, source_id: int = Form(...), file: UploadFile = File(...),
                    actor: Actor = person) -> document_service.UploadResult:
    """Upload a PDF or Word file to a source registered to this research. Text is extracted
    into passages with page or paragraph locators."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # never read more than the limit allows
    with acting_as(actor):
        return document_service.upload_document(session_id, source_id, file.filename or "document", data)


@router.get("/documents/{document_id}/file", tags=["documents"])
def download_document(document_id: int, actor: Actor = person) -> Response:
    with acting_as(actor):
        stored = document_service.read_document_file(document_id)
    safe = "".join(ch for ch in stored.filename if ch.isalnum() or ch in "._- ")[:150] or "document"
    return Response(stored.data, media_type=stored.mime_type,
                    headers={"Content-Disposition": f'attachment; filename="{safe}"',
                             "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.get("/documents/{document_id}/passages", tags=["documents"])
def document_passages(document_id: int, q: str | None = Query(None, max_length=200),
                      limit: int = Query(100, ge=1, le=300), actor: Actor = person) -> list[dict]:
    with acting_as(actor):
        return [{"id": c.id, "index": c.chunk_index, "text": c.text, "locator": " ".join(c.locator)}
                for c in document_service.document_chunks(document_id, q, limit)]


# --- Evidence and claims (read) ------------------------------------------------------------------


@router.get("/research/sessions/{session_id}/evidence", tags=["evidence"])
def list_evidence(session_id: int, actor: Actor = person) -> list:
    with acting_as(actor):
        research_service.get_session(session_id)
        return evidence_service.session_evidence(session_id)


@router.get("/research/sessions/{session_id}/claims", tags=["evidence"])
def list_claims(session_id: int, actor: Actor = person) -> list:
    with acting_as(actor):
        research_service.get_session(session_id)
        return evidence_service.session_claims(session_id)


# --- Reader and Analyst --------------------------------------------------------------------------


@router.post("/research/sessions/{session_id}/agents/reader", tags=["agents"])
def run_reader(session_id: int, actor: Actor = person) -> dict:
    """Start the Reader in the background; follow it with GET /agent-runs/{id}/events."""
    with acting_as(actor):
        _one_run_at_a_time(actor)
        return {"run": runtime.get_run(start_reader(session_id))}


@router.post("/research/sessions/{session_id}/agents/analyst", tags=["agents"])
def run_analyst(session_id: int, actor: Actor = person) -> dict:
    """Start the Analyst in the background; follow it with GET /agent-runs/{id}/events."""
    with acting_as(actor):
        _one_run_at_a_time(actor)
        return {"run": runtime.get_run(start_analyst(session_id))}


# --- Review inbox -------------------------------------------------------------------------------


@router.get("/proposals", tags=["proposals"])
def review_inbox(status: AgentProposalStatus = AgentProposalStatus.UNREVIEWED,
                 kind: AgentProposalKind | None = None, actor: Actor = person) -> list[dict]:
    """Proposals across all research sessions, newest first, with each session's title."""
    with acting_as(actor):
        titles = dict(research_service.session_choices())
        items = proposal_service.list_proposals(status=status)
        return [{**p.__dict__, "session_title": titles.get(p.research_session_id)}
                for p in items if kind is None or p.kind == kind.value]
