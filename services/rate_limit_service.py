"""Per-person rate limits (P0 T12; ``docs/PRODUCT_AUDIT.md`` §C8.2, decision D-28).

- AI-starting requests: at most ``AI_REQUESTS_PER_10_MINUTES`` (default 30) per person in any
  10 minutes. An agent run, a Co-pilot question, a plan draft, claim extraction and a support
  check each count once, when a person asks for them.
- Uploads: at most ``UPLOADS_PER_HOUR`` (default 20) per person in any hour.
- Agent runs: one active run per person (the rule that already existed) and, new, one per
  research session (``agents/runtime.py`` ``create_run``).

Work a background job does (a run's own model calls, automatic full-text downloads, the
nightly Discovery run) is not counted again: the request that started it already was. Work
with no person behind it (local development) isn't counted either.

``RATE_LIMITS_ENABLED=false`` turns the new limits off (rollback); the one-run-per-person rule
stays on regardless, as before. A refused request is not counted.

The count and the new row are written in one transaction under a per-person lock (a
PostgreSQL advisory lock; on SQLite the first statement, a delete, takes the database's write
lock), so parallel requests can't all slip under the limit.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, text

from config import get_settings
from core.access import current_actor
from core.database import session_scope
from core.exceptions import ResearchRoomError
from core.models import RateLimitEvent

AI = "ai"
UPLOAD = "upload"
WINDOWS = {AI: timedelta(minutes=10), UPLOAD: timedelta(hours=1)}
_LOCK_KEY = 72_000_012  # PostgreSQL advisory lock class for per-person limits


class RateLimited(ResearchRoomError):
    def __init__(self, message: str, retry_after_seconds: int):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def in_background_job() -> bool:
    from agents import jobs  # agents.jobs imports services

    return jobs._current_lease.get() is not None


def person_lock(s, user_id: int) -> None:
    """Serialise one person's limit checks (and run starts) until the transaction ends."""
    if s.get_bind().dialect.name == "postgresql":
        s.execute(text("SELECT pg_advisory_xact_lock(:k, :u)"), {"k": _LOCK_KEY, "u": user_id})


def applies() -> bool:
    """Whether a request now should be counted: limits on, a person behind it, not a job."""
    actor = current_actor()
    return (get_settings().rate_limits_enabled and actor is not None and actor.user_id is not None
            and not in_background_job())


def _limit(kind: str) -> int:
    settings = get_settings()
    return settings.ai_requests_per_10_minutes if kind == AI else settings.uploads_per_hour


def count_in(s, kind: str) -> None:
    """Count one request of ``kind`` for the current person inside ``s`` (the caller's
    transaction), or raise ``RateLimited``. Does nothing when ``applies()`` is false."""
    if not applies():
        return
    user_id = current_actor().user_id
    now, window = _now(), WINDOWS[kind]
    since = now - window
    # First statement: a write, so SQLite takes its write lock here (see the module docstring).
    s.execute(delete(RateLimitEvent).where(RateLimitEvent.actor_id == user_id, RateLimitEvent.kind == kind,
                                           RateLimitEvent.created_at < since))
    person_lock(s, user_id)
    used, oldest = s.execute(select(func.count(), func.min(RateLimitEvent.created_at)).where(
        RateLimitEvent.actor_id == user_id, RateLimitEvent.kind == kind,
        RateLimitEvent.created_at >= since)).one()
    limit = _limit(kind)
    if used >= limit:
        wait = max(1, math.ceil(((_aware(oldest) + window) - now).total_seconds())) if oldest else 60
        raise RateLimited(_message(kind, limit, wait), wait)
    s.add(RateLimitEvent(actor_id=user_id, kind=kind, created_at=now))
    s.flush()


def count(kind: str) -> None:
    """Count one request of ``kind`` in its own transaction (see ``count_in``)."""
    if not applies():
        return
    with session_scope() as s:
        count_in(s, kind)


def _message(kind: str, limit: int, wait: int) -> str:
    minutes = max(1, math.ceil(wait / 60))
    when = f"about {minutes} minute{'s' if minutes != 1 else ''}"
    if kind == AI:
        return (f"You've started {limit} AI requests in the last 10 minutes, which is the most allowed. "
                f"Try again in {when}.")
    return f"You've uploaded {limit} files in the last hour, which is the most allowed. Try again in {when}."


__all__ = ["AI", "UPLOAD", "RateLimited", "applies", "count", "count_in", "in_background_job", "person_lock"]
