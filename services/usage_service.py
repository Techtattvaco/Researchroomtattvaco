"""AI usage and quality over time, for the Admin page (AI-native Phase 6).

- ``daily`` and ``by_operation`` sum ``ai_usage_logs`` (one row per model call, written by
  ``LLMService``): calls, failures, tokens and cost. Cost is known only when the deployment sets
  AI_INPUT_COST_PER_MILLION and AI_OUTPUT_COST_PER_MILLION; tokens are always recorded.
- ``eval_runs`` lists results of the live quality suites (``python -m ops.eval_agents``).
Admin-only (``system.view``): it reveals usage across the whole workspace.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import case, func, select

from core.access import requires
from core.database import session_scope
from core.models import AIUsageLog, EvalRun

MAX_DAYS = 90


@dataclass(frozen=True)
class UsageRow:
    key: str               # a day (YYYY-MM-DD) or an operation name
    calls: int
    failures: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


def _since(days: int) -> datetime:
    days = max(1, min(days, MAX_DAYS))
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return start - timedelta(days=days - 1)


def _columns():
    return (func.count().label("calls"),
            func.sum(case((AIUsageLog.status != "succeeded", 1), else_=0)).label("failures"),
            func.coalesce(func.sum(AIUsageLog.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(AIUsageLog.output_tokens), 0).label("output_tokens"),
            func.sum(AIUsageLog.cost_usd).label("cost_usd"))


def _row(key, r) -> UsageRow:
    return UsageRow(str(key), int(r.calls), int(r.failures or 0), int(r.input_tokens), int(r.output_tokens),
                    round(float(r.cost_usd), 6) if r.cost_usd is not None else None)


@requires("system.view")
def daily(days: int = 30) -> list[UsageRow]:
    """One row per day (UTC), oldest first, including days with no calls."""
    since = _since(days)
    with session_scope() as s:
        rows = s.execute(select(AIUsageLog.created_at, AIUsageLog.status, AIUsageLog.input_tokens,
                                AIUsageLog.output_tokens, AIUsageLog.cost_usd)
                         .where(AIUsageLog.created_at >= since)).all()
    buckets: dict[date, list] = {}
    for created, status, tin, tout, cost in rows:
        d = (created if created.tzinfo else created.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).date()
        b = buckets.setdefault(d, [0, 0, 0, 0, None])
        b[0] += 1
        b[1] += status != "succeeded"
        b[2] += tin or 0
        b[3] += tout or 0
        if cost is not None:
            b[4] = (b[4] or 0) + cost
    out, day = [], since.date()
    while day <= datetime.now(timezone.utc).date():
        c, f, i, o, cost = buckets.get(day, [0, 0, 0, 0, None])
        out.append(UsageRow(day.isoformat(), c, f, i, o, round(cost, 6) if cost is not None else None))
        day += timedelta(days=1)
    return out


@requires("system.view")
def by_operation(days: int = 30) -> list[UsageRow]:
    """Totals per operation (e.g. ``agent:scout``, ``copilot``), most tokens first."""
    with session_scope() as s:
        rows = s.execute(select(AIUsageLog.operation, *_columns()).where(AIUsageLog.created_at >= _since(days))
                         .group_by(AIUsageLog.operation)).all()
    out = [_row(r.operation, r) for r in rows]
    return sorted(out, key=lambda r: -(r.input_tokens + r.output_tokens))


@dataclass(frozen=True)
class EvalRunView:
    id: int
    suite: str
    model: str
    prompts: dict
    cases: int
    passed: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    git_commit: str | None
    created_at: datetime
    failures: list


def record_eval_run(*, suite: str, model: str, prompts: dict, cases: int, passed: int, input_tokens: int,
                    output_tokens: int, cost_usd: float | None, git_commit: str | None, details: dict) -> int:
    """Store a live quality-suite result (called by ``ops.eval_agents``, an operator command)."""
    with session_scope() as s:
        run = EvalRun(suite=suite, model=model, prompts=prompts, cases=cases, passed=passed,
                      input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost_usd,
                      git_commit=git_commit, details=details)
        s.add(run)
        s.flush()
        return run.id


@requires("system.view")
def eval_runs(limit: int = 30) -> list[EvalRunView]:
    with session_scope() as s:
        runs = s.scalars(select(EvalRun).order_by(EvalRun.created_at.desc(), EvalRun.id.desc()).limit(min(limit, 200)))
        return [EvalRunView(r.id, r.suite, r.model, dict(r.prompts or {}), r.cases, r.passed, r.input_tokens,
                            r.output_tokens, r.cost_usd, r.git_commit, r.created_at,
                            [c for c in (r.details or {}).get("cases", []) if not c.get("passed")][:20])
                for r in runs]
