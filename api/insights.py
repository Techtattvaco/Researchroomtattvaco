"""HTTP API for search by meaning, AI usage and quality (AI-native Phase 6). Registered by
``api.main.create_app``; errors map to statuses there.

- ``GET /library/search``: keyword and meaning search over the Knowledge Library (anyone signed in).
- ``GET /admin/usage``, ``GET /admin/evals``: AI usage by day and operation, and live
  quality-suite results (admins: ``system.view``).
- ``GET /admin/search-index``, ``POST /admin/search-index/run``: indexing status, and index now
  (``settings.manage``).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from agents import indexing, jobs
from api.auth import current_request_actor
from config import get_settings
from core.access import Actor, acting_as, require
from services import embedding_service, usage_service
from services.library_search_service import KINDS, SearchFilters, search_combined

PREFIX = "/api/v1"
router = APIRouter(prefix=PREFIX)
person = Depends(current_request_actor)


@router.get("/library/search", tags=["library"])
def library_search(q: str = Query(min_length=2, max_length=200), kinds: str | None = None,
                   session_id: int | None = None, actor: Actor = person) -> dict:
    """Search what the team has recorded, by words and by meaning. ``kinds``: comma-separated
    (source, claim, evidence, passage, dossier, idea, project); default all."""
    wanted = tuple(k for k in (kinds or "").split(",") if k in KINDS) or KINDS
    with acting_as(actor):
        r = search_combined(q, SearchFilters(kinds=wanted, research_session_id=session_id))
        return {"query": r.query, "meaning_enabled": r.meaning_enabled,
                "hits": [{**h.hit.__dict__, "badges": [list(b) for b in h.hit.badges], "match": h.match,
                          "similarity": round(h.similarity, 3) if h.similarity is not None else None}
                         for h in r.hits]}


@router.get("/admin/usage", tags=["admin"])
def usage(days: int = Query(30, ge=1, le=90), actor: Actor = person) -> dict:
    with acting_as(actor):
        return {"days": days, "daily": usage_service.daily(days), "by_operation": usage_service.by_operation(days),
                "pricing_configured": get_settings().ai_pricing_configured}


@router.get("/admin/evals", tags=["admin"])
def evals(actor: Actor = person) -> list[usage_service.EvalRunView]:
    with acting_as(actor):
        return usage_service.eval_runs()


@router.get("/admin/search-index", tags=["admin"])
def search_index(actor: Actor = person) -> embedding_service.IndexStatus:
    with acting_as(actor):
        require("system.view")
        return embedding_service.status()


@router.post("/admin/search-index/run", tags=["admin"])
def index_now(actor: Actor = person) -> dict:
    """Queue an indexing job now (normally the worker does this every few minutes)."""
    with acting_as(actor):
        require("settings.manage")
        if not embedding_service.enabled():
            return {"queued": False, "message": "Search by meaning is not configured (EMBEDDINGS_PROVIDER)."}
        job_id = jobs.enqueue(indexing.INDEX_JOB, params={"limit": indexing.LIMIT_PER_JOB})
        return {"queued": True, "job_id": job_id}
