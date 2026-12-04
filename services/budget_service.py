"""The daily AI budget: workspace caps, per-person shares, and reservations (P0 T11).

Rules (``docs/PRODUCT_AUDIT.md`` §C8.2, decisions D-28 and D-32):

- A call may start only if, counting today's recorded usage, every call still in flight
  (its reservation), and this call's largest possible usage, the workspace stays within each
  configured cap (``AI_DAILY_TOKEN_LIMIT``, ``AI_DAILY_COST_LIMIT_USD``).
- A person may use up to their share of each cap (``AI_USER_DAILY_SHARE``, default 0.40, or an
  owner's override for them). Beyond it they may *borrow* unused capacity only while at least
  ``AI_SHARED_RESERVE`` of the cap (default 0.25) would still be free after the call. Borrowed
  calls are marked in the usage log.
- The check and the reservation happen in one transaction under a lock (a PostgreSQL advisory
  lock; on SQLite the first write takes the database's single write lock), so parallel calls
  can't all pass the same check: no overshoot.
- A reservation is this call's largest possible usage: its input, counted conservatively
  (``CHARS_PER_TOKEN`` characters per token), plus its output limit. It is deleted in the same
  transaction that records the call's usage, or when the call fails; if the process dies, it
  expires after ``RESERVATION_TTL``.

With no caps configured there is nothing to share or reserve, and calls start freely. Work
with no person behind it (local development) is held to the workspace caps only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, text

from config import Settings
from core.access import current_actor, requires
from core.database import session_scope
from core.exceptions import ResearchRoomError
from core.models import AIBudgetOverride, AIBudgetReservation, AIUsageLog, User
from repositories import audit_repository as audit

RESERVATION_TTL = timedelta(minutes=10)
CHARS_PER_TOKEN = 3            # real text averages about 4; 3 over-counts on purpose
DEFAULT_OUTPUT_ESTIMATE = 4096  # for a prompt that sets no output limit
_LOCK_KEY = 72_000_011         # PostgreSQL advisory lock for the workspace budget


class BudgetRefused(ResearchRoomError):
    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


@dataclass(frozen=True)
class Reservation:
    id: int | None      # None when no cap is configured (nothing reserved)
    borrowed: bool


def estimate_tokens(input_chars: int, max_output_tokens: int | None) -> int:
    """The most a call can use: its input, over-counted, plus its output limit."""
    return math.ceil(input_chars / CHARS_PER_TOKEN) + (max_output_tokens or DEFAULT_OUTPUT_ESTIMATE)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lock(s) -> None:
    if s.get_bind().dialect.name == "postgresql":
        s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    # SQLite: the delete that follows is the transaction's first write and takes the database's
    # write lock until commit, which serialises budget checks the same way.


def _active_share(s, actor_id: int | None, settings: Settings, now: datetime) -> float:
    if actor_id is None:
        return 1.0
    override = s.scalar(select(AIBudgetOverride).where(AIBudgetOverride.user_id == actor_id))
    if override is not None and (override.expires_at is None or _aware(override.expires_at) > now):
        return override.share
    return settings.ai_user_daily_share


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _totals(s, since: datetime, now: datetime, actor_id: int | None = None, *, person: bool = False):
    """(tokens, cost) recorded since ``since`` plus (tokens, cost) reserved and not expired."""
    used = select(func.coalesce(func.sum(AIUsageLog.total_tokens), 0),
                  func.coalesce(func.sum(AIUsageLog.cost_usd), 0.0)).where(AIUsageLog.created_at >= since)
    held = select(func.coalesce(func.sum(AIBudgetReservation.tokens), 0),
                  func.coalesce(func.sum(AIBudgetReservation.cost_usd), 0.0)).where(AIBudgetReservation.expires_at > now)
    if person:
        used = used.where(AIUsageLog.actor_id == actor_id)
        held = held.where(AIBudgetReservation.actor_id == actor_id)
    u, h = s.execute(used).one(), s.execute(held).one()
    return int(u[0]) + int(h[0]), float(u[1]) + float(h[1])


def reserve(settings: Settings, *, tokens: int, cost_usd: float | None, actor_id: int | None) -> Reservation:
    """Check the caps and shares for a call of at most ``tokens`` (and ``cost_usd``), and hold
    that amount until the call is recorded. Raises ``BudgetRefused`` with a message to show."""
    caps: list[tuple[str, float, float]] = []
    if settings.ai_daily_token_limit is not None:
        caps.append(("tokens", float(settings.ai_daily_token_limit), float(tokens)))
    if settings.ai_daily_cost_limit_usd is not None and cost_usd is not None:
        caps.append(("cost", float(settings.ai_daily_cost_limit_usd), float(cost_usd)))
    if not caps:
        return Reservation(None, False)
    now = _now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    with session_scope() as s:
        _lock(s)
        s.execute(delete(AIBudgetReservation).where(AIBudgetReservation.expires_at <= now))
        workspace = _totals(s, day, now)
        share = _active_share(s, actor_id, settings, now)
        mine = _totals(s, day, now, actor_id, person=True) if share < 1.0 else None
        borrowed = False
        for dim, cap, estimate in caps:
            i = 0 if dim == "tokens" else 1
            total = workspace[i] + estimate
            if total > cap:
                raise BudgetRefused(_workspace_message(dim, workspace[i], cap, estimate))
            if mine is not None and mine[i] + estimate > share * cap:
                if cap - total >= settings.ai_shared_reserve * cap:
                    borrowed = True  # unused capacity, with the reserve still free afterwards
                else:
                    raise BudgetRefused(_share_message(share))
        row = AIBudgetReservation(actor_id=actor_id, tokens=tokens, cost_usd=cost_usd, expires_at=now + RESERVATION_TTL)
        s.add(row)
        s.flush()
        return Reservation(row.id, borrowed)


def release(s, reservation: Reservation | None) -> None:
    """Drop a reservation inside the caller's transaction (the one that records the usage)."""
    if reservation is not None and reservation.id is not None:
        s.execute(delete(AIBudgetReservation).where(AIBudgetReservation.id == reservation.id))


def release_now(reservation: Reservation | None) -> None:
    if reservation is not None and reservation.id is not None:
        with session_scope() as s:
            release(s, reservation)


def _workspace_message(dim: str, used: float, cap: float, estimate: float) -> str:
    tokens = dim == "tokens"
    setting = "AI_DAILY_TOKEN_LIMIT" if tokens else "AI_DAILY_COST_LIMIT_USD"
    fmt = (lambda v: f"{int(v):,} tokens") if tokens else (lambda v: f"${v:.4f}")
    kind = "usage" if tokens else "spending"
    if used >= cap:
        head = f"Today's AI {kind} limit has been reached ({fmt(used)} of {fmt(cap)}, counting calls in progress)."
    else:
        head = (f"Not enough of today's AI {kind} limit is left for this request: {fmt(used)} of {fmt(cap)} is used "
                f"or in progress, and this request may need up to {fmt(estimate)}.")
    return f"{head} It resets at 00:00 UTC; an admin can raise {setting}."


def _share_message(share: float) -> str:
    return (f"You've used your share of today's AI budget ({share:.0%} of the daily limit), and the rest is kept "
            "for others. It resets at 00:00 UTC; an owner can change your share.")


# --- Per-person overrides (owners) -------------------------------------------------------------


@dataclass(frozen=True)
class ShareView:
    user_id: int
    share: float
    is_override: bool
    reason: str | None
    expires_at: datetime | None


@requires("budget.manage")
def set_share(user_id: int, share: float, reason: str, expires_at: datetime | None = None) -> ShareView:
    """Set one person's share of the daily AI budget (0.05–1.0), with a reason; audited."""
    reason = (reason or "").strip()
    if not 0.05 <= share <= 1.0:
        raise BudgetRefused("A share must be between 0.05 and 1.0 of the daily budget.")
    if len(reason) < 3:
        raise BudgetRefused("Give a reason for changing this person's AI budget share.")
    if expires_at is not None and _aware(expires_at) <= _now():
        raise BudgetRefused("The expiry must be in the future.")
    from services.research_service import NotFoundError  # research_service imports llm_service

    actor = current_actor()
    with session_scope() as s:
        if s.get(User, user_id) is None:
            raise NotFoundError(f"User {user_id} not found")
        row = s.scalar(select(AIBudgetOverride).where(AIBudgetOverride.user_id == user_id))
        before = None if row is None else {"share": row.share, "expires_at": _iso(row.expires_at)}
        if row is None:
            row = AIBudgetOverride(user_id=user_id, share=share, reason=reason)
            s.add(row)
        row.share, row.reason, row.expires_at = share, reason, expires_at
        row.set_by = actor.user_id if actor else None
        audit.record(s, "ai_budget.share_set", "user", user_id,
                     {"before": before, "after": {"share": share, "expires_at": _iso(expires_at)}, "reason": reason})
    return ShareView(user_id, share, True, reason, expires_at)


@requires("budget.manage")
def clear_share(user_id: int, reason: str) -> None:
    """Return a person to the default share; audited."""
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise BudgetRefused("Give a reason for changing this person's AI budget share.")
    with session_scope() as s:
        row = s.scalar(select(AIBudgetOverride).where(AIBudgetOverride.user_id == user_id))
        if row is None:
            return
        audit.record(s, "ai_budget.share_cleared", "user", user_id,
                     {"before": {"share": row.share, "expires_at": _iso(row.expires_at)}, "reason": reason})
        s.delete(row)


@requires("budget.manage")
def get_share(user_id: int, settings: Settings | None = None) -> ShareView:
    from config import get_settings

    settings = settings or get_settings()
    with session_scope() as s:
        row = s.scalar(select(AIBudgetOverride).where(AIBudgetOverride.user_id == user_id))
        active = row is not None and (row.expires_at is None or _aware(row.expires_at) > _now())
        if active:
            return ShareView(user_id, row.share, True, row.reason, row.expires_at)
    return ShareView(user_id, settings.ai_user_daily_share, False, None, None)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
