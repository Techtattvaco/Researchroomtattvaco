"""Background indexing for search by meaning (AI-native Phase 6).

Every ``EVERY_SECONDS`` the worker's poller checks, without calling the embedding service,
whether any record lacks a vector or has changed. If so, it queues one indexing job (at most one
per window, by a dedupe key), acting as the earliest active owner. The job embeds new and
changed records in batches; keyword search works meanwhile.
"""

from __future__ import annotations

import time

from agents import jobs
from services import embedding_service

INDEX_JOB = "embeddings:index"
EVERY_SECONDS = 300
LIMIT_PER_JOB = 2000


@jobs.handler(INDEX_JOB)
def _index(ctx: jobs.JobContext) -> None:
    result = embedding_service.index_pending(limit=ctx.params.get("limit", LIMIT_PER_JOB))
    if result.error:
        raise jobs.user_error(result.error)


@jobs.every(EVERY_SECONDS, "embeddings")
def queue_indexing_if_needed() -> int | None:
    """Queue an indexing job when something needs embedding. Returns the job id, if any."""
    if not embedding_service.enabled() or not embedding_service.needs_indexing():
        return None
    actor = jobs.system_actor()
    if actor is None:
        return None
    window = int(time.time() // EVERY_SECONDS)
    return jobs.enqueue(INDEX_JOB, params={"limit": LIMIT_PER_JOB}, actor=actor, dedupe_key=f"embeddings:{window}")
