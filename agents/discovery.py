"""The Discovery agent (AI-native Phase 4): runs nightly and fills the Discovery Feed.

It reads the themes of active research sessions, searches the catalogue for work published
in the past year (``SINCE_DAYS``) that isn't already in the feed, and proposes two kinds of candidate (stored unreviewed):
- **new sources** for a listed session (``propose_source``);
- **subject ideas**, each backed by at least two works found in this run (``propose_subject``).

Rules enforced in code, not left to the prompt:
- Only works returned by this run's own searches can be proposed or cited.
- No retracted works; nothing already in the feed this year or registered to the session.
- Limits on searches and on each kind of candidate.

It runs as the Discovery account (``DISCOVERY_RUN_AS``, else the earliest active owner), which
needs the editor role or higher. The nightly trigger is idempotent per date.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from agents import jobs
from agents.runtime import AgentDefinition, Limits, RunContext, Tool, create_run, execute_run, record_note
from config import get_settings
from core.access import Actor, acting_as, current_actor, requires
from core.database import session_scope
from core.enums import AgentRunStatus, DiscoveryKind, MemberRole, ResearchSessionStatus
from core.models import AgentRun, User
from core.models import ResearchSession as SessionRow
from prompts.discovery_agent import DISCOVERY_AGENT
from services import discovery_service, research_service, source_service
from services.evidence_service import RuleViolation

SINCE_DAYS = 365  # history moves slowly: "new" means published this past year and not yet in the feed
MAX_SEARCHES = 6
SEARCH_LIMIT = 6
MAX_SOURCES = 6
MAX_SUBJECTS = 3
MAX_SESSIONS = 6
MIN_SUBJECT_WORKS = 2
MAX_SUBJECT_WORKS = 5
ABSTRACT_CHARS = 160
ACTIVE = (ResearchSessionStatus.DRAFT, ResearchSessionStatus.PLANNING, ResearchSessionStatus.IN_PROGRESS,
          ResearchSessionStatus.UNDER_REVIEW)
NIGHTLY_JOB = "discovery:nightly"
RUN_NOW_JOB = "discovery:now"


class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(description="Short keyword query, 2-6 words.")


class ProposeSourceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(description="The exact `id` of a result returned by search_recent in this run.")
    session_id: int = Field(description="The session_id of the active research this source matters to.")
    reason: str = Field(description="One sentence: why it matters to that session's question.")


class ProposeSubjectArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(description="A short working title for the subject (3-12 words).")
    logline: str = Field(description="One or two sentences: the story, as the results support it.")
    source_ids: list[str] = Field(description="The `id`s of 2-5 results from this run that support the idea.")
    reason: str = Field(description="One sentence: why this would make a strong documentary or film.")


def _search(ctx: RunContext, args: SearchArgs) -> dict:
    query = " ".join(args.query.split())[:200]
    if not query:
        return {"error": "Empty query."}
    done = ctx.scratch.get("searches", 0)
    if done >= MAX_SEARCHES:
        raise RuleViolation(f"Search limit reached ({MAX_SEARCHES}). Propose from what you have, then call finish.")
    ctx.scratch["searches"] = done + 1
    response = source_service.search(query, limit=SEARCH_LIMIT, published_since=ctx.scratch["since"])
    seen, known = ctx.scratch.setdefault("seen", {}), ctx.scratch["known"]
    results = []
    for c in response.results:
        seen[c.external_id] = (c, query)
        item = {"id": c.external_id, "title": c.title[:200], "published": c.publication_date or c.publication_year,
                "by": ", ".join(c.authors[:2]) or None, "abstract": (c.abstract_preview or "")[:ABSTRACT_CHARS] or None}
        if c.is_retracted:
            item["retracted"] = True
        if c.external_id in known:
            item["already_known"] = True
        results.append({k: v for k, v in item.items() if v is not None})
    return {"query": query, "results": results}


def _seen(ctx: RunContext, source_id: str):
    seen = ctx.scratch.get("seen", {})
    if source_id not in seen:
        raise RuleViolation(f"Unknown id {source_id!r}. Only use ids returned by search_recent in this run.")
    candidate, query = seen[source_id]
    if candidate.is_retracted:
        raise RuleViolation(f"{source_id} is retracted and cannot be proposed.")
    return candidate, query


def _propose_source(ctx: RunContext, args: ProposeSourceArgs) -> dict:
    candidate, query = _seen(ctx, args.source_id)
    sessions = ctx.scratch["sessions"]
    if args.session_id not in sessions:
        raise RuleViolation("That session_id is not one of the active sessions listed.")
    if args.source_id in ctx.scratch["known"] or (candidate.provider, candidate.external_id) in sessions[args.session_id]:
        raise RuleViolation("This work is already known (in the feed or registered to the session).")
    proposed = ctx.scratch.setdefault("sources", [])
    if len(proposed) >= MAX_SOURCES:
        raise RuleViolation("New-source limit reached. Call finish.")
    item_id = discovery_service.record_candidate(
        run_id=ctx.run_id, kind=DiscoveryKind.SOURCE, title=candidate.title, rationale=args.reason.strip(),
        summary=candidate.abstract_preview, works=[discovery_service.candidate_payload(candidate, query)],
        research_session_id=args.session_id)
    proposed.append(item_id)
    ctx.scratch["known"].add(args.source_id)
    return {"discovery_item": item_id, "status": "candidate"}


def _propose_subject(ctx: RunContext, args: ProposeSubjectArgs) -> dict:
    ids = list(dict.fromkeys(args.source_ids))
    if not MIN_SUBJECT_WORKS <= len(ids) <= MAX_SUBJECT_WORKS:
        raise RuleViolation(f"A subject idea needs {MIN_SUBJECT_WORKS}-{MAX_SUBJECT_WORKS} supporting results.")
    works = [_seen(ctx, i) for i in ids]
    title = " ".join(args.title.split())
    if not 3 <= len(title) <= 200 or len(args.logline.strip()) < 20:
        raise RuleViolation("Give a short title and a logline of at least a sentence.")
    if title.lower() in ctx.scratch["subject_titles"]:
        raise RuleViolation("That subject idea is already in the feed.")
    proposed = ctx.scratch.setdefault("subjects", [])
    if len(proposed) >= MAX_SUBJECTS:
        raise RuleViolation("Subject-idea limit reached. Call finish.")
    item_id = discovery_service.record_candidate(
        run_id=ctx.run_id, kind=DiscoveryKind.SUBJECT, title=title, summary=args.logline.strip(),
        rationale=args.reason.strip(), works=[discovery_service.candidate_payload(c, q) for c, q in works])
    proposed.append(item_id)
    ctx.scratch["subject_titles"].add(title.lower())
    return {"discovery_item": item_id, "status": "candidate"}


DISCOVERY = AgentDefinition(
    name="discovery",
    template=DISCOVERY_AGENT,
    tools=(
        Tool("search_recent", "Search the scholarly catalogue for work published recently. Up to 6 results with ids.",
             SearchArgs, _search),
        Tool("propose_source", "Propose a recent work as a new source for one active session. Editors review it.",
             ProposeSourceArgs, _propose_source),
        Tool("propose_subject", "Propose a subject idea backed by 2-5 results from this run. Editors review it.",
             ProposeSubjectArgs, _propose_subject),
    ),
    limits=Limits(max_steps=12, max_tokens=60_000, max_seconds=300),
)


# --- Who it runs as ---------------------------------------------------------------------------

EDITORIAL = (MemberRole.EDITOR.value, MemberRole.ADMIN.value, MemberRole.OWNER.value)


def discovery_account() -> Actor:
    """``DISCOVERY_RUN_AS`` if set (an active editor or higher), else the earliest active owner."""
    wanted = get_settings().discovery_run_as
    with session_scope() as s:
        if wanted:
            user = s.scalars(select(User).where(User.email == wanted)).first()
            if user is None or not user.is_active or user.role not in EDITORIAL:
                raise jobs.user_error(f"DISCOVERY_RUN_AS ({wanted}) must be an active editor, admin or owner.")
        else:
            user = s.scalars(select(User).where(User.role == MemberRole.OWNER.value, User.is_active.is_(True))
                             .order_by(User.created_at, User.id)).first()
            if user is None:
                raise jobs.user_error("No active owner to run Discovery as. Set DISCOVERY_RUN_AS.")
        return Actor(user.id, user.email, user.display_name, user.role)


# --- Starting it ------------------------------------------------------------------------------


def schedule_nightly(today: date | None = None) -> tuple[int, bool]:
    """Queue tonight's Discovery run, at most once per date. Returns (job id, newly queued).
    Called by the nightly trigger, which has no signed-in person."""
    today = today or datetime.now(timezone.utc).date()
    key = f"discovery:{today.isoformat()}"
    existing = jobs.job_for_key(key)
    if existing is not None:
        return existing.id, False
    actor = discovery_account()
    with acting_as(actor):
        run_id = create_run(DISCOVERY, goal=f"Nightly Discovery for {today.isoformat()}", on_request=False)
        job_id = jobs.enqueue(NIGHTLY_JOB, run_id=run_id, dedupe_key=key, params={"date": today.isoformat()})
    if jobs.get_job(job_id).run_id != run_id:  # lost a race with another trigger: drop the spare run
        jobs.fail_run(run_id, "Another trigger already queued tonight's Discovery run.")
        return job_id, False
    return job_id, True


@requires("editorial.decide")
def start_now(llm=None) -> int:
    """Run Discovery now, as the editor who asked (e.g. to try it out). Returns the run id."""
    if discovery_service.discovery_running():
        raise RuleViolation("Discovery is already running. Wait for it to finish.")
    today = datetime.now(timezone.utc).date()
    run_id = create_run(DISCOVERY, goal=f"Discovery (started by {current_actor().display_name})")
    jobs.enqueue(RUN_NOW_JOB, run_id=run_id, llm=llm, params={"date": today.isoformat()})
    return run_id


def _active_sessions() -> list[tuple[int, str, str]]:
    with session_scope() as s:
        return [(r.id, r.title, r.research_question) for r in s.scalars(
            select(SessionRow).where(SessionRow.status.in_([st.value for st in ACTIVE]))
            .order_by(SessionRow.updated_at.desc(), SessionRow.id.desc()).limit(MAX_SESSIONS))]


@jobs.handler(NIGHTLY_JOB)
@jobs.handler(RUN_NOW_JOB)
def _discovery_job(ctx: jobs.JobContext) -> None:
    today = date.fromisoformat(ctx.params["date"])
    since = today - timedelta(days=SINCE_DAYS)
    active = _active_sessions()
    if not active:
        record_note(ctx.run_id, "No active research sessions, so there is nothing to search for tonight.")
        with session_scope() as s:
            run = s.get(AgentRun, ctx.run_id)
            run.status, run.finished_at = AgentRunStatus.COMPLETED.value, datetime.now(timezone.utc)
            run.summary = "No active research sessions; nothing to search for."
        return
    lines, registered = [], {}
    for sid, title, question in active:
        plan = research_service.latest_plan(sid)
        themes = "; ".join((plan.plan.get("search_themes") or [])[:5]) if plan else ""
        lines.append(f"- session_id {sid}: {title[:120]}. Question: {question[:300]}"
                     + (f" Themes: {themes}" if themes else ""))
        registered[sid] = source_service.registered_keys(sid)
    subject_titles = discovery_service.recent_subject_titles()
    variables = {"today": today.isoformat(), "since": since.isoformat(), "sessions": "\n".join(lines),
                 "recent_subjects": "; ".join(subject_titles[:20]) or "(none)",
                 "max_sources": str(MAX_SOURCES), "max_subjects": str(MAX_SUBJECTS)}
    scratch = {"since": since, "sessions": registered, "known": discovery_service.known_work_ids(),
               "subject_titles": {t.lower() for t in subject_titles}}
    execute_run(DISCOVERY, ctx.run_id, variables=variables, scratch=scratch, llm=ctx.llm)


__all__ = ["DISCOVERY", "discovery_account", "schedule_nightly", "start_now"]
