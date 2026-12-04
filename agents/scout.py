"""The Scout agent: search the catalogue and propose sources for a research session.

Tools (each runs as the person who started the run):
- ``search_sources``  → ``source_service.search`` (OpenAlex). Results are remembered for
  the run, so the Scout can only propose works it actually saw (no invented sources).
- ``propose_source``  → ``proposal_service.propose_source`` (stored as unreviewed).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from agents import jobs
from agents.runtime import (AgentDefinition, Limits, RunContext, RunResult, Tool, create_run,
                            execute_run, record_note)
from core.access import requires
from core.enums import PlanReviewStatus
from core.exceptions import AIError
from prompts.scout_agent import SCOUT_AGENT
from services import proposal_service, research_service, source_service
from services.evidence_service import RuleViolation
from services.llm_service import LLMService

MAX_PROPOSALS = 5
MAX_SEARCHES = 4
SEARCH_LIMIT = 6
ABSTRACT_CHARS = 160


class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(description="Short keyword query, 2-6 words.")


class ProposeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(description="The exact `id` of a result returned by search_sources in this run.")
    reason: str = Field(description="One sentence: why this source matters for the research question.")


def _search(ctx: RunContext, args: SearchArgs) -> dict:
    query = " ".join(args.query.split())[:200]
    if not query:
        return {"error": "Empty query."}
    # Enforced here, not just asked for in the prompt: a live run on a thin topic made 8
    # searches and ran out of steps before proposing or reporting.
    done, limit = ctx.scratch.get("searches", 0), ctx.scratch.get("max_searches", MAX_SEARCHES)
    if done >= limit:
        raise RuleViolation(f"Search limit reached ({limit}). Propose from the results you have, "
                            "or record the gaps, then call finish.")
    ctx.scratch["searches"] = done + 1
    response = source_service.search(query, limit=SEARCH_LIMIT)
    seen = ctx.scratch.setdefault("seen", {})
    registered = ctx.scratch.setdefault("registered", set())
    results = []
    for c in response.results:
        seen[c.external_id] = (c, query)
        # Compact on purpose: every result stays in the conversation for later turns, and
        # providers meter tokens per minute. Omit empty fields; flags only when true.
        item = {"id": c.external_id, "title": c.title[:200], "year": c.publication_year,
                "by": ", ".join(c.authors[:2]) or None, "cited": c.cited_by_count,
                "abstract": (c.abstract_preview or "")[:ABSTRACT_CHARS] or None}
        if c.is_open_access:
            item["open_access"] = True
        if c.is_retracted:
            item["retracted"] = True
        if (c.provider, c.external_id) in registered:
            item["already_registered"] = True
        results.append({k: v for k, v in item.items() if v is not None})
    return {"query": query, "matches": response.total_count, "results": results}


def _propose(ctx: RunContext, args: ProposeArgs) -> dict:
    seen = ctx.scratch.get("seen", {})
    if args.source_id not in seen:
        raise RuleViolation("Unknown source id. Only propose ids returned by search_sources in this run.")
    candidate, query = seen[args.source_id]
    if candidate.is_retracted:
        raise RuleViolation("This work is retracted and cannot be proposed.")
    if ctx.scratch.get("open_access_only") and not candidate.is_open_access:
        raise RuleViolation("This run can only use works with an open-access full text (marked open_access in "
                            "the results). Propose an open-access work, or search again.")
    if (candidate.provider, candidate.external_id) in ctx.scratch.get("registered", set()):
        raise RuleViolation("This source is already registered to the session.")
    proposed = ctx.scratch.setdefault("proposed", set())
    if args.source_id not in proposed and len(proposed) >= ctx.scratch.get("max_proposals", MAX_PROPOSALS):
        raise RuleViolation("Proposal limit reached. Call finish with your report.")
    if ctx.research_session_id is None:
        raise RuleViolation("This run is not attached to a research session.")
    p = proposal_service.propose_source(ctx.run_id, ctx.research_session_id, candidate, query, args.reason)
    proposed.add(args.source_id)
    return {"proposal_id": p.id, "status": p.status, "title": p.title}


SCOUT = AgentDefinition(
    name="scout",
    template=SCOUT_AGENT,
    tools=(
        Tool("search_sources", "Search the scholarly catalogue (OpenAlex). Returns up to 6 results with ids.",
             SearchArgs, _search),
        Tool("propose_source", "Propose one search result for a person to review. Never registers or verifies.",
             ProposeArgs, _propose),
    ),
    limits=Limits(max_steps=10, max_tokens=40_000, max_seconds=90),
)


@requires("research.write")
def run_scout(research_session_id: int, *, max_proposals: int = MAX_PROPOSALS,
              limits: Limits | None = None, llm: LLMService | None = None) -> RunResult:
    """Start and run the Scout for a session, synchronously (Phase 0; Phase 4 moves runs to a worker)."""
    run_id = _create(research_session_id, limits)
    return execute_run(SCOUT, run_id, llm=llm, **_inputs(research_session_id, max_proposals))


@requires("research.write")
def start_scout(research_session_id: int, *, max_proposals: int = MAX_PROPOSALS,
                limits: Limits | None = None, llm: LLMService | None = None) -> int:
    """Create the Scout's run and queue it as a background job; returns the run id at once.

    Problems found before the run starts (session not found, no permission) raise here.
    """
    run_id = _create(research_session_id, limits)
    jobs.enqueue(SCOUT_JOB, run_id=run_id, llm=llm,
                 params={"research_session_id": research_session_id, "max_proposals": max_proposals,
                         "plan_first": False})
    return run_id


@requires("research.write")
def start_research(research_session_id: int, *, max_proposals: int = MAX_PROPOSALS,
                   limits: Limits | None = None, llm: LLMService | None = None) -> int:
    """One click from question to source shortlist, in the background, on one run timeline.

    1. Plan: use the latest plan unless there is none or it was rejected; then draft a new
       one (stored unreviewed, like any AI plan). If drafting fails, search from the question.
    2. Scout: search and propose sources for review, guided by the plan's search themes.
    """
    research_service.get_session(research_session_id)  # not found / no access: raise now
    run_id = _create(research_session_id, limits, goal_prefix="Plan and find sources for")
    jobs.enqueue(SCOUT_JOB, run_id=run_id, llm=llm,
                 params={"research_session_id": research_session_id, "max_proposals": max_proposals,
                         "plan_first": True})
    return run_id


SCOUT_JOB = "agent:scout"


@jobs.handler(SCOUT_JOB)
def _scout_job(ctx: jobs.JobContext) -> None:
    """Runs when the job starts (possibly after a restart): the inputs reflect the session then."""
    sid, run_id = ctx.params["research_session_id"], ctx.run_id
    if ctx.params.get("plan_first"):
        ensure_plan(sid, run_id, ctx.llm)
    execute_run(SCOUT, run_id, llm=ctx.llm, **_inputs(sid, ctx.params.get("max_proposals", MAX_PROPOSALS)))


def ensure_plan(sid: int, run_id: int, llm=None) -> None:
    """Use the latest plan unless there is none or it was rejected; then draft one (stored
    unreviewed). Notes on ``run_id``'s timeline say which. A failed draft is noted, not raised."""
    plan = research_service.latest_plan(sid)
    if plan is None or plan.review_status == PlanReviewStatus.REJECTED:
        record_note(run_id, "Drafting a research plan…", event="plan_started")
        try:
            new = research_service.generate_plan(sid, llm=llm)
            record_note(run_id, f"Drafted research plan version {new.version}. It needs an editor's review.",
                        event="plan_ready", plan_version=new.version)
        except AIError as exc:
            record_note(run_id, f"Couldn't draft a plan ({exc.user_message}) Searching from the question instead.",
                        event="plan_failed")
    else:
        record_note(run_id, f"Using research plan version {plan.version} ({plan.review_status}).",
                    event="plan_reused", plan_version=plan.version)


def _create(research_session_id: int, limits: Limits | None, goal_prefix: str = "Find and propose sources for") -> int:
    detail = research_service.get_session(research_session_id)
    return create_run(SCOUT, goal=f"{goal_prefix}: {detail.research_question}",
                      research_session_id=research_session_id, limits=limits)


def _inputs(research_session_id: int, max_proposals: int) -> dict:
    """The Scout's prompt variables and private memory, from the session's current state."""
    max_proposals = max(1, min(max_proposals, 10))
    detail = research_service.get_session(research_session_id)
    plan = research_service.latest_plan(research_session_id)
    themes = (plan.plan.get("search_themes") or []) if plan else []
    theme_text = "; ".join(themes) or "(no plan yet: derive queries from the question)"
    if plan and plan.review_status != PlanReviewStatus.ACCEPTED:
        theme_text += " (plan not yet accepted by an editor)"
    registered_views = source_service.session_sources(research_session_id)
    registered = "; ".join(v.title for v in registered_views[:30]) or "(none)"
    return dict(
        variables={"title": detail.title, "question": detail.research_question, "themes": theme_text,
                   "registered": registered, "max_proposals": str(max_proposals)},
        scratch={"registered": {(v.provider, v.external_id) for v in registered_views if v.external_id},
                 "max_proposals": max_proposals},
    )
