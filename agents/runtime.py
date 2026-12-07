"""The agent loop.

A run is one agent working toward one goal on behalf of one person:

1. The model sees the agent's versioned instructions, the goal, and its tools.
2. Each turn it calls tools; the runtime validates the arguments, runs the tool as the
   person (same permission checks as the UI), records the step, and returns the result.
3. The run ends when the agent calls ``finish`` with a report that validates against the
   agent's output schema, or when a limit (steps, tokens, seconds) is hit, or when a
   person asks it to stop.

Safety rules enforced here, not left to the prompt:
- Tool arguments are validated with strict schemas; invalid calls are returned to the
  model as errors, never executed.
- A tool that is refused (permission, rule violation, not found) reports that to the
  model; an unexpected exception fails the run without leaking internals.
- Every step is stored in ``agent_steps``; every model call also in ``ai_usage_logs``.
- Prompt text and raw model output are not stored.
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select

from core.access import current_actor, requires
from core.database import session_scope
from core.enums import AgentRunStatus, AgentStepKind
from core.exceptions import AIError, ResearchRoomError
from core.logging_config import get_logger
from core.models import AgentProposal, AgentRun, AgentStep
from integrations.llm import ToolSpec, tool_result_item, user_item
from prompts.base import PromptTemplate
from services.evidence_service import RuleViolation
from services.llm_service import LLMService
from services.research_service import NotFoundError

log = get_logger("agents")

FINISH_TOOL = "finish"
MAX_RESULT_CHARS = 4000      # what the model sees from one tool result
MAX_RECORDED_CHARS = 1500    # what the run timeline stores per tool result
MAX_NUDGES = 1               # times the agent is reminded to call finish
WRAP_UP_STEPS_LEFT = 3       # warn when this many model turns remain…
WRAP_UP_FRACTION = 0.6       # …or this share of the token or time budget is used
WRAP_UP_MESSAGE = ("Your limits are nearly reached. Make any last essential tool calls in this turn, "
                   "then call `finish` with your report. Do not start new searches.")
FINAL_TURN_MESSAGE = "This is your final turn. Call `finish` now with your report."


class RunLimitError(ResearchRoomError):
    pass


@dataclass(frozen=True)
class Limits:
    max_steps: int = 8        # model turns
    max_tokens: int = 40_000  # total tokens across the run
    max_seconds: int = 90     # wall-clock; keeps synchronous runs inside a web request


@dataclass
class RunContext:
    """What a tool can see about the run it is part of. ``scratch`` is per-run memory
    (e.g. the search results a Scout has actually seen, so it cannot propose others)."""

    run_id: int
    research_session_id: int | None
    scratch: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[RunContext, Any], dict | list]

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, strict_schema(self.args_model))


_AGENTS: dict[str, "AgentDefinition"] = {}


@dataclass(frozen=True)
class AgentDefinition:
    name: str
    template: PromptTemplate          # instructions + goal template; output_schema = finish report
    tools: tuple[Tool, ...]
    limits: Limits = Limits()

    def __post_init__(self) -> None:
        # Background jobs refer to agents by name, so a queued run can be rebuilt after a restart.
        # The first definition of a name wins: a later one with the same name (e.g. a test's
        # variant) must never replace the agent that queued runs expect.
        _AGENTS.setdefault(self.name, self)

    def tool_specs(self) -> list[ToolSpec]:
        finish = ToolSpec(FINISH_TOOL, "End the run with your final report. Call this exactly once, last.",
                          strict_schema(self.template.output_schema))
        return [t.spec() for t in self.tools] + [finish]

    @property
    def fingerprint(self) -> str:
        """Prompt hash plus every tool definition: changes when anything the model sees changes."""
        payload = json.dumps({"prompt": self.template.content_hash,
                              "tools": [s.__dict__ for s in self.tool_specs()]}, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()


def strict_schema(model: type[BaseModel]) -> dict:
    """JSON schema for strict function calling: every property required, no extras.

    Nested models are inlined (no ``$defs``/``$ref``): not every OpenAI-compatible provider
    resolves references in tool schemas.
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def inline(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                return inline(copy.deepcopy(defs[ref.rsplit("/", 1)[1]]))
            return {k: inline(v) for k, v in node.items()}
        if isinstance(node, list):
            return [inline(v) for v in node]
        return node

    schema = inline(schema)

    def fix(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"])
                node["additionalProperties"] = False
            # Schema keywords strict mode rejects or ignores. A *property* named "title" is a
            # dict (its schema), so only the string-valued "title" keyword is removed.
            if isinstance(node.get("title"), str):
                del node["title"]
            node.pop("default", None)
            for value in list(node.values()):
                fix(value)
        elif isinstance(node, list):
            for value in node:
                fix(value)

    fix(schema)
    return schema


# --- Run lifecycle -----------------------------------------------------------------------


@dataclass(frozen=True)
class RunResult:
    run_id: int
    status: str
    summary: str | None
    report: dict | None
    error: str | None
    steps_used: int
    tokens_used: int


MAX_ACTIVE_RUNS_PER_PERSON = 1


@requires("research.write")
def create_run(agent: AgentDefinition, *, goal: str, research_session_id: int | None = None,
               limits: Limits | None = None, on_request: bool = True) -> int:
    """Create a queued run. When a person asks for it (``on_request``, outside a background
    job), it counts as an AI request and is refused if they already have an active run or, with
    rate limits on, if the session already has one (P0 T12, D-28). ``on_request=False`` is for
    scheduled work such as the nightly Discovery run."""
    from services import rate_limit_service as limits_  # services.rate_limit_service imports agents.jobs

    limits = limits or agent.limits
    actor = current_actor()
    checked = on_request and actor is not None and actor.user_id is not None and not limits_.in_background_job()
    with session_scope() as s:
        if checked:
            limits_.count_in(s, limits_.AI)  # first: takes the write lock on SQLite
            limits_.person_lock(s, actor.user_id)
            _refuse_if_busy(s, actor.user_id, research_session_id)
        run = AgentRun(agent=agent.name, prompt_name=agent.template.name, prompt_version=agent.template.version,
                       prompt_hash=agent.fingerprint, goal=goal, research_session_id=research_session_id,
                       created_by=actor.user_id, max_steps=limits.max_steps, max_tokens=limits.max_tokens,
                       max_seconds=limits.max_seconds, status=AgentRunStatus.QUEUED.value)
        s.add(run)
        s.flush()
        return run.id


@requires("research.write")
def request_stop(run_id: int) -> str:
    """Ask a running agent to stop after its current step. Only its owner or an admin may."""
    actor = current_actor()
    with session_scope() as s:
        run = s.get(AgentRun, run_id)
        if run is None or not _visible(run):
            raise NotFoundError(f"Agent run {run_id} not found")
        if run.created_by != actor.user_id and not actor.can("settings.manage"):
            raise RuleViolation("Only the person who started this run, or an admin, can stop it.")
        if run.status in (AgentRunStatus.QUEUED.value, AgentRunStatus.RUNNING.value):
            run.status = AgentRunStatus.STOP_REQUESTED.value
        return run.status


@requires("research.write")
def execute_run(agent: AgentDefinition, run_id: int, *, variables: dict[str, str],
                llm: LLMService | None = None, scratch: dict[str, Any] | None = None) -> RunResult:
    """Run the agent loop to completion. Must be called as the person who created the run.

    ``scratch`` seeds the run's private memory (visible to its tools only).

    Inside a background job, the run's own writes (status, timeline) are fenced by the job's
    lease, and the lease is checked before every model call: a worker that lost its lease stops
    without writing anything more (``jobs.LeaseLost`` propagates to the job runner).
    """
    from agents import jobs

    llm = llm or LLMService()
    actor = current_actor()
    with jobs.job_session() as s:
        run = s.get(AgentRun, run_id)
        if run is None:
            raise ResearchRoomError(f"Agent run {run_id} not found")
        if run.created_by != actor.user_id:
            raise ResearchRoomError("An agent run must execute as the person who started it.")
        if run.status == AgentRunStatus.STOP_REQUESTED.value:  # stopped while it was being prepared
            run.status, run.finished_at = AgentRunStatus.STOPPED.value, _now()
            run.error = "Stopped by a person before it started."
            return RunResult(run_id, run.status, None, None, run.error, 0, 0)
        if run.status != AgentRunStatus.QUEUED.value:
            raise ResearchRoomError(f"Run {run_id} is {run.status}, not queued.")
        run.status, run.started_at = AgentRunStatus.RUNNING.value, _now()
        limits = Limits(run.max_steps, run.max_tokens, run.max_seconds)
        ctx = RunContext(run_id=run.id, research_session_id=run.research_session_id, scratch=dict(scratch or {}))
        # Notes recorded while the run was prepared (e.g. drafting a plan) come first.
        seq = s.scalar(select(func.max(AgentStep.seq)).where(AgentStep.run_id == run_id)) or 0

    tools = {t.name: t for t in agent.tools}
    specs = agent.tool_specs()
    items: list[dict] = [user_item(agent.template.render(**variables).input_text)]
    started = time.monotonic()
    steps = tokens = nudges = 0
    warned = final_offered = False
    cost: float | None = None

    def record(kind: AgentStepKind, *, tool: str | None = None, data: dict | None = None, **extra) -> None:
        nonlocal seq
        seq += 1
        with jobs.job_session() as s:
            s.add(AgentStep(run_id=run_id, seq=seq, kind=kind.value, tool_name=tool, data=data or {}, **extra))
            r = s.get(AgentRun, run_id)
            r.steps_used, r.tokens_used, r.cost_usd = steps, tokens, cost

    def finish(status: AgentRunStatus, *, summary: str | None = None, report: dict | None = None,
               error: str | None = None) -> RunResult:
        with jobs.job_session() as s:
            r = s.get(AgentRun, run_id)
            r.status, r.summary, r.error, r.finished_at = status.value, summary, error, _now()
            r.steps_used, r.tokens_used, r.cost_usd = steps, tokens, cost
        log.info("agent run %s %s: agent=%s steps=%s tokens=%s", run_id, status.value, agent.name, steps, tokens)
        return RunResult(run_id, status.value, summary, report, error, steps, tokens)

    try:
        while True:
            jobs.ensure_lease()
            if _stop_requested(run_id):
                record(AgentStepKind.NOTE, data={"message": "Stopped by a person."})
                return finish(AgentRunStatus.STOPPED, error="Stopped by a person before finishing.")
            # Every run should end with a report. The last turn offers only `finish`: either the
            # last allowed step, or one grace turn when the time or token limit is reached (a
            # rate-limited provider can make turns slow). A second breach fails the run.
            grace = False
            try:
                _check_limits(limits, steps, tokens, started)
            except RunLimitError as exc:
                if final_offered or steps >= limits.max_steps:
                    raise
                grace = True
                record(AgentStepKind.NOTE, data={"message": f"{exc} One final turn to report."})
            if not warned and not grace and _near_limits(limits, steps, tokens, started):
                warned = True
                items.append(user_item(WRAP_UP_MESSAGE))
                record(AgentStepKind.NOTE, data={"message": "Near its limits: asked to wrap up."})
            last_turn = grace or limits.max_steps - steps == 1
            if last_turn:
                final_offered = True
                items.append(user_item(FINAL_TURN_MESSAGE))
                if not grace:
                    record(AgentStepKind.NOTE, data={"message": "Final turn: only finish is available."})

            step = llm.run_tool_step(agent.template, operation=f"agent:{agent.name}", input_items=items,
                                     tools=specs[-1:] if last_turn else specs,
                                     research_session_id=ctx.research_session_id)
            turn = step.turn
            steps += 1
            tokens += turn.usage.total_tokens or 0
            if step.cost_usd is not None:
                cost = round((cost or 0) + step.cost_usd, 8)
            record(AgentStepKind.MODEL_CALL, data={"tool_calls": [c.name for c in turn.tool_calls]},
                   ai_usage_log_id=step.usage_log_id, input_tokens=turn.usage.input_tokens,
                   output_tokens=turn.usage.output_tokens, latency_ms=turn.latency_ms)

            if not turn.tool_calls:
                if nudges >= MAX_NUDGES:
                    record(AgentStepKind.ERROR, data={"message": "Agent ended without calling finish."})
                    return finish(AgentRunStatus.FAILED, error="The agent stopped without a final report.")
                nudges += 1
                items.append(user_item(f"Call the `{FINISH_TOOL}` tool now with your final report."))
                continue

            items.extend(turn.items)
            for call in turn.tool_calls:
                if call.name == FINISH_TOOL:
                    try:
                        report = agent.template.output_schema.model_validate_json(call.arguments)
                    except ValidationError as exc:
                        error = {"error": f"Invalid report: {_short_errors(exc)}"}
                        _return(items, call.call_id, error)
                        record(AgentStepKind.TOOL_CALL, tool=FINISH_TOOL,
                               data={"arguments": _safe_json(call.arguments), "result": _clip(error, MAX_RECORDED_CHARS)})
                        continue
                    data = report.model_dump()
                    # The model's summary is narrative; record what actually happened beside it
                    # (a live run once claimed four proposals when three were recorded).
                    record(AgentStepKind.FINISH, tool=FINISH_TOOL,
                           data={"report": data, "recorded": _recorded(run_id)})
                    return finish(AgentRunStatus.COMPLETED, summary=data.get("summary"), report=data)

                # Only tools offered this turn may run (on the final turn, that is just `finish`).
                result = _run_tool(None if last_turn else tools.get(call.name), call.name, call.arguments, ctx)
                _return(items, call.call_id, result)
                record(AgentStepKind.TOOL_CALL, tool=call.name,
                       data={"arguments": _safe_json(call.arguments), "result": _clip(result, MAX_RECORDED_CHARS)})
    except jobs.LeaseLost:
        raise  # another worker or recovery owns the job now: write nothing more
    except RunLimitError as exc:
        record(AgentStepKind.ERROR, data={"message": str(exc)})
        return finish(AgentRunStatus.FAILED, error=str(exc))
    except AIError as exc:
        record(AgentStepKind.ERROR, data={"message": exc.user_message, "type": exc.__class__.__name__})
        return finish(AgentRunStatus.FAILED, error=exc.user_message)
    except Exception as exc:  # never leave a run stuck in "running"
        log.exception("agent run %s crashed", run_id)
        record(AgentStepKind.ERROR, data={"message": "Internal error", "type": exc.__class__.__name__})
        return finish(AgentRunStatus.FAILED, error="The agent hit an internal error and was stopped.")


@requires("research.write")
def record_note(run_id: int, message: str, **data: Any) -> None:
    """Add a note to a run's timeline (e.g. preparation before the agent loop starts)."""
    actor = current_actor()
    with session_scope() as s:
        run = s.get(AgentRun, run_id)
        if run is None or run.created_by != actor.user_id:
            raise NotFoundError(f"Agent run {run_id} not found")
        seq = (s.scalar(select(func.max(AgentStep.seq)).where(AgentStep.run_id == run_id)) or 0) + 1
        s.add(AgentStep(run_id=run_id, seq=seq, kind=AgentStepKind.NOTE.value, data={"message": message, **data}))


@requires("research.write")
def execute_in_background(agent: AgentDefinition, run_id: int, *, variables: dict[str, str],
                          scratch: dict[str, Any] | None = None, llm: LLMService | None = None) -> int:
    """Queue ``execute_run`` as a durable background job, acting as the current person, and
    return the job id at once. The run starts immediately when the worker has a free slot.

    The job stores the agent's name, ``variables`` and ``scratch``, so it can be rebuilt after a
    restart. Both must therefore be plain JSON (strings, numbers, lists, dicts). For set-up that
    must happen when the run starts, register a handler in ``agents.jobs`` instead.
    Follow progress with ``get_run``; the timeline is written step by step.
    """
    from agents import jobs

    try:
        params = json.loads(json.dumps({"agent": agent.name, "variables": variables, "scratch": scratch or {}}))
    except TypeError as exc:
        raise TypeError(f"{agent.name}: variables and scratch must be plain JSON to run in the background ({exc}).") \
            from None
    if params["variables"] != variables or params["scratch"] != (scratch or {}):  # tuples and sets don't survive
        raise TypeError(f"{agent.name}: variables and scratch must be plain JSON (no tuples or sets).")
    return jobs.enqueue(AGENT_JOB, params=params, run_id=run_id, llm=llm)


AGENT_JOB = "agent"


def agent_named(name: str) -> AgentDefinition:
    if name not in _AGENTS:
        from agents import jobs

        jobs._load_handlers()
    if name not in _AGENTS:
        raise ResearchRoomError(f"Unknown agent {name!r}.")
    return _AGENTS[name]


def _run_agent_job(ctx) -> None:
    agent = agent_named(ctx.params["agent"])
    execute_run(agent, ctx.run_id, variables=ctx.params["variables"], scratch=ctx.params.get("scratch") or {},
                llm=ctx.llm)


def _run_tool(tool: Tool | None, name: str, arguments: str, ctx: RunContext) -> dict | list:
    if tool is None:
        return {"error": f"Unknown tool {name!r}."}
    try:
        args = tool.args_model.model_validate_json(arguments)
    except ValidationError as exc:
        return {"error": f"Invalid arguments: {_short_errors(exc)}"}
    try:
        return tool.fn(ctx, args)
    except ResearchRoomError as exc:  # refused by a rule or permission: tell the agent, keep going
        return {"error": exc.user_message}


def _check_limits(limits: Limits, steps: int, tokens: int, started: float) -> None:
    if steps >= limits.max_steps:
        raise RunLimitError(f"Step limit reached ({limits.max_steps} steps) before the agent finished.")
    if tokens >= limits.max_tokens:
        raise RunLimitError(f"Token limit reached ({tokens:,} of {limits.max_tokens:,}) before the agent finished.")
    if time.monotonic() - started >= limits.max_seconds:
        raise RunLimitError(f"Time limit reached ({limits.max_seconds}s) before the agent finished.")


def _near_limits(limits: Limits, steps: int, tokens: int, started: float) -> bool:
    """True when the next turn should be the agent's last chance to finish properly."""
    return (limits.max_steps - steps <= WRAP_UP_STEPS_LEFT
            or tokens >= limits.max_tokens * WRAP_UP_FRACTION
            or time.monotonic() - started >= limits.max_seconds * WRAP_UP_FRACTION)


def _recorded(run_id: int) -> dict:
    """What the run actually saved, stored beside the model's own summary."""
    from core.models import DiscoveryItem

    recorded = {"proposals": _proposal_count(run_id)}
    with session_scope() as s:
        candidates = s.scalar(select(func.count()).select_from(DiscoveryItem).where(DiscoveryItem.run_id == run_id))
    if candidates:
        recorded["candidates"] = candidates
    return recorded


def _proposal_count(run_id: int) -> int:
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(AgentProposal).where(AgentProposal.run_id == run_id)) or 0


def _stop_requested(run_id: int) -> bool:
    with session_scope() as s:
        return s.scalar(select(AgentRun.status).where(AgentRun.id == run_id)) == AgentRunStatus.STOP_REQUESTED.value


def _return(items: list[dict], call_id: str, result: Any) -> None:
    items.append(tool_result_item(call_id, _clip(result, MAX_RESULT_CHARS)))


def _clip(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 20] + "…[truncated]"


def _safe_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return raw[:500]


def _short_errors(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()[:5])


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Reading runs (timeline) ----------------------------------------------------------------


@dataclass(frozen=True)
class StepView:
    seq: int
    kind: str
    tool_name: str | None
    data: dict
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int | None
    created_at: datetime


@dataclass(frozen=True)
class RunView:
    id: int
    agent: str
    prompt: str
    goal: str
    status: str
    research_session_id: int | None
    created_by: int | None
    steps_used: int
    tokens_used: int
    max_steps: int
    max_tokens: int
    max_seconds: int
    cost_usd: float | None
    summary: str | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    steps: list[StepView]


def _visible(run: AgentRun) -> bool:
    actor = current_actor()
    return actor is not None and (run.created_by == actor.user_id or actor.can("system.view"))


def get_run(run_id: int) -> RunView:
    """A run and its timeline. Visible to the person who started it and to admins."""
    if current_actor() is None:
        raise NotFoundError(f"Agent run {run_id} not found")
    with session_scope() as s:
        run = s.get(AgentRun, run_id)
        if run is None or not _visible(run):
            raise NotFoundError(f"Agent run {run_id} not found")
        steps = s.scalars(select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.seq)).all()
        return RunView(run.id, run.agent, f"{run.prompt_name} v{run.prompt_version}", run.goal, run.status,
                       run.research_session_id, run.created_by, run.steps_used, run.tokens_used, run.max_steps,
                       run.max_tokens, run.max_seconds, run.cost_usd, run.summary, run.error, run.created_at,
                       run.started_at, run.finished_at,
                       [StepView(st.seq, st.kind, st.tool_name, dict(st.data or {}), st.input_tokens,
                                 st.output_tokens, st.latency_ms, st.created_at) for st in steps])


def list_runs(research_session_id: int | None = None, limit: int = 50) -> list[RunView]:
    """Recent runs the current person may see (their own; admins see all)."""
    actor = current_actor()
    if actor is None:
        return []
    with session_scope() as s:
        stmt = select(AgentRun).order_by(AgentRun.created_at.desc(), AgentRun.id.desc()).limit(min(limit, 200))
        if research_session_id is not None:
            stmt = stmt.where(AgentRun.research_session_id == research_session_id)
        if not actor.can("system.view"):
            stmt = stmt.where(AgentRun.created_by.is_(None) if actor.user_id is None
                              else AgentRun.created_by == actor.user_id)
        ids = list(s.scalars(stmt.with_only_columns(AgentRun.id)))
    return [get_run(i) for i in ids]


STALE_AFTER = timedelta(minutes=10)  # a run "active" longer than this was cut off (e.g. a restart)


def _active(s, *conditions) -> int:
    return s.scalar(select(func.count()).select_from(AgentRun).where(
        *conditions, AgentRun.status.in_([AgentRunStatus.QUEUED.value, AgentRunStatus.RUNNING.value]),
        AgentRun.created_at >= _now() - STALE_AFTER)) or 0


def _refuse_if_busy(s, user_id: int, research_session_id: int | None) -> None:
    from config import get_settings

    if _active(s, AgentRun.created_by == user_id) >= MAX_ACTIVE_RUNS_PER_PERSON:
        raise RuleViolation("You already have an agent running. Wait for it to finish or stop it.")
    if (research_session_id is not None and get_settings().rate_limits_enabled
            and _active(s, AgentRun.research_session_id == research_session_id) >= 1):
        raise RuleViolation("An agent is already running in this research session. "
                            "Wait for it to finish, or ask the person who started it to stop it.")


def count_active_runs(user_id: int | None) -> int:
    """Queued or running runs for this person, ignoring stale ones left by a crash or restart."""
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(AgentRun).where(
            AgentRun.created_by.is_(None) if user_id is None else AgentRun.created_by == user_id,
            AgentRun.status.in_([AgentRunStatus.QUEUED.value, AgentRunStatus.RUNNING.value]),
            AgentRun.created_at >= _now() - STALE_AFTER)) or 0


def _register_agent_job() -> None:
    from agents import jobs

    jobs.handler(AGENT_JOB)(_run_agent_job)


_register_agent_job()
