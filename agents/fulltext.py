"""Background job: find and attach an open-access full text for a source (see
``services.fulltext_service``). Lives in ``agents`` so the worker always finds the handler."""

from __future__ import annotations

from agents import jobs
from core.enums import FullTextStatus
from services import fulltext_service


@jobs.handler(fulltext_service.JOB)
def _fetch_fulltext(ctx: jobs.JobContext) -> None:
    source_id = ctx.params["source_id"]
    try:
        fulltext_service.fetch(ctx.params["research_session_id"], source_id)
    except Exception:
        fulltext_service._set(source_id, FullTextStatus.FAILED,
                              note="Something went wrong while looking for a copy. Try again.")
        raise
