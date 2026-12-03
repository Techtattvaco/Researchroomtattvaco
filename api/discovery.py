"""HTTP API for the Discovery Feed and the nightly trigger (AI-native Phase 4). Registered by
``api.main.create_app``; errors map to statuses there.

- Feed and decisions run as the signed-in person (``acting_as``): anyone signed in may read the
  feed; approving and rejecting need the editor role (checked in ``discovery_service``).
- ``POST /schedules/discovery`` is the nightly trigger (a GitHub Actions schedule calls it). It
  has no signed-in person: it needs the ``X-Cron-Secret`` header to match ``CRON_SECRET``, and is
  refused outright when ``CRON_SECRET`` isn't set. It is idempotent per date.
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from agents import discovery, runtime
from api.auth import current_request_actor
from config import get_settings
from core.access import Actor, acting_as
from core.enums import DiscoveryKind, DiscoveryStatus
from services import discovery_service

PREFIX = "/api/v1"
router = APIRouter(prefix=PREFIX)
person = Depends(current_request_actor)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=2000)
    research_session_id: int | None = Field(default=None, description="Approve a new source: also add it here.")


@router.get("/discovery", tags=["discovery"])
def feed(status: DiscoveryStatus | None = DiscoveryStatus.CANDIDATE, kind: DiscoveryKind | None = None,
         actor: Actor = person) -> dict:
    """Discovery candidates (unreviewed by default), counts by status, and the last run."""
    with acting_as(actor):
        return {"items": discovery_service.feed(status.value if status else None, kind.value if kind else None),
                "counts": discovery_service.counts(), "last_run": discovery_service.last_run()}


@router.post("/discovery/run", tags=["discovery"])
def run_now(actor: Actor = person) -> dict:
    """Run Discovery now (editors), as the person who asked. Follow it with /agent-runs/{id}/events."""
    with acting_as(actor):
        return {"run": runtime.get_run(discovery.start_now())}


@router.post("/discovery/{item_id}/approve", tags=["discovery"])
def approve(item_id: int, body: Decision | None = None, actor: Actor = person) -> discovery_service.FeedItem:
    body = body or Decision()
    with acting_as(actor):
        return discovery_service.approve(item_id, research_session_id=body.research_session_id, note=body.note)


@router.post("/discovery/{item_id}/reject", tags=["discovery"])
def reject(item_id: int, body: Decision | None = None, actor: Actor = person) -> discovery_service.FeedItem:
    with acting_as(actor):
        return discovery_service.reject(item_id, note=(body or Decision()).note)


@router.post("/schedules/discovery", tags=["schedules"], include_in_schema=False)
def nightly_trigger(x_cron_secret: str | None = Header(default=None)) -> JSONResponse:
    secret = get_settings().cron_secret
    if not secret:
        return JSONResponse({"error": "NotConfigured", "message": "CRON_SECRET is not set."}, status_code=503)
    if not x_cron_secret or not hmac.compare_digest(x_cron_secret.encode(), secret.encode()):
        return JSONResponse({"error": "Forbidden", "message": "Wrong or missing X-Cron-Secret."}, status_code=403)
    job_id, queued = discovery.schedule_nightly()
    return JSONResponse({"job_id": job_id, "queued": queued}, status_code=202 if queued else 200)
