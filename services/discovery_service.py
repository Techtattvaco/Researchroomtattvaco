"""The Discovery Feed (AI-native Phase 4): candidates the nightly Discovery agent proposes, for
editors to approve or reject.

Two kinds (``DiscoveryKind``):
- **source**: a newly published catalogue work relevant to an active research session.
  Approving it can also register it to that session (or another), exactly as found.
- **subject**: a new subject idea, backed by works the agent's own searches returned.

Candidates arrive with status ``candidate`` (unreviewed). Approving or rejecting is an editorial
decision (``editorial.decide``); every decision is audited. Rows from before Phase 4 (no kind)
are still listed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from core.access import current_actor, requires
from core.database import session_scope
from core.enums import AgentRunStatus, DiscoveryKind, DiscoveryStatus
from core.models import AgentRun, DiscoveryItem, ResearchSession
from integrations.sources.base import SourceCandidate
from repositories import audit_repository as audit
from services import source_service
from services.evidence_service import RuleViolation
from services.research_service import NotFoundError

CATEGORY = {DiscoveryKind.SOURCE.value: "New source", DiscoveryKind.SUBJECT.value: "Subject idea"}
KNOWN_WINDOW = timedelta(days=365)


@dataclass(frozen=True)
class FeedItem:
    id: int
    kind: str | None
    status: str
    title: str
    summary: str | None
    rationale: str | None
    works: list[dict]
    research_session_id: int | None
    session_title: str | None
    run_id: int | None
    review_note: str | None
    result_ref: str | None
    created_at: datetime
    reviewed_at: datetime | None


@dataclass(frozen=True)
class LastRun:
    id: int
    status: str
    summary: str | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


def candidate_payload(candidate: SourceCandidate, query: str) -> dict:
    """A work exactly as the catalogue returned it (so approving it can register it unchanged)."""
    return {**asdict(candidate), "authors": list(candidate.authors), "query": query}


def _candidate(work: dict) -> SourceCandidate:
    fields = {k: v for k, v in work.items() if k in SourceCandidate.__dataclass_fields__}
    fields["authors"] = tuple(fields.get("authors") or ())
    return SourceCandidate(**fields)


# --- Written by the Discovery agent -----------------------------------------------------------


@requires("research.write")
def record_candidate(*, run_id: int, kind: DiscoveryKind, title: str, summary: str | None, rationale: str,
                     works: list[dict], research_session_id: int | None = None) -> int:
    with session_scope() as s:
        item = DiscoveryItem(title=title[:300], summary=summary, category=CATEGORY[kind.value], kind=kind.value,
                             rationale=rationale, payload={"works": works}, run_id=run_id,
                             research_session_id=research_session_id, status=DiscoveryStatus.CANDIDATE.value)
        s.add(item)
        s.flush()
        audit.record(s, "discovery.proposed", "discovery_item", item.id,
                     {"kind": kind.value, "run_id": run_id, "works": [w.get("external_id") for w in works]})
        return item.id


def known_work_ids() -> set[str]:
    """Catalogue ids already in the feed this past year, so the same work isn't proposed again."""
    since = datetime.now(timezone.utc) - KNOWN_WINDOW
    with session_scope() as s:
        payloads = s.scalars(select(DiscoveryItem.payload).where(DiscoveryItem.created_at >= since,
                                                                 DiscoveryItem.payload.is_not(None)))
        return {w.get("external_id") for p in payloads for w in (p or {}).get("works", []) if w.get("external_id")}


def recent_subject_titles(days: int = 90) -> list[str]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with session_scope() as s:
        return list(s.scalars(select(DiscoveryItem.title).where(DiscoveryItem.kind == DiscoveryKind.SUBJECT.value,
                                                                DiscoveryItem.created_at >= since)
                              .order_by(DiscoveryItem.created_at.desc()).limit(40)))


# --- The feed ---------------------------------------------------------------------------------


def feed(status: str | None = DiscoveryStatus.CANDIDATE.value, kind: str | None = None,
         limit: int = 100) -> list[FeedItem]:
    """Discovery candidates, newest first. Any signed-in person may read the feed."""
    if current_actor() is None:
        return []
    with session_scope() as s:
        stmt = (select(DiscoveryItem, ResearchSession.title)
                .outerjoin(ResearchSession, ResearchSession.id == DiscoveryItem.research_session_id)
                .order_by(DiscoveryItem.created_at.desc(), DiscoveryItem.id.desc()).limit(min(limit, 300)))
        if status:
            stmt = stmt.where(DiscoveryItem.status == status)
        if kind:
            stmt = stmt.where(DiscoveryItem.kind == kind)
        return [_item(d, title) for d, title in s.execute(stmt).all()]


def counts() -> dict[str, int]:
    with session_scope() as s:
        return dict(s.execute(select(DiscoveryItem.status, func.count()).group_by(DiscoveryItem.status)).all())


def last_run() -> LastRun | None:
    """The most recent Discovery run (any signed-in person may see when the feed last filled)."""
    if current_actor() is None:
        return None
    with session_scope() as s:
        r = s.scalars(select(AgentRun).where(AgentRun.agent == "discovery")
                      .order_by(AgentRun.created_at.desc(), AgentRun.id.desc()).limit(1)).first()
        return None if r is None else LastRun(r.id, r.status, r.summary, r.error, r.created_at, r.finished_at)


def discovery_running() -> bool:
    with session_scope() as s:
        return (s.scalar(select(func.count()).select_from(AgentRun).where(
            AgentRun.agent == "discovery",
            AgentRun.status.in_([AgentRunStatus.QUEUED.value, AgentRunStatus.RUNNING.value]),
            AgentRun.created_at >= datetime.now(timezone.utc) - timedelta(minutes=15))) or 0) > 0


def _item(d: DiscoveryItem, session_title: str | None) -> FeedItem:
    works = list((d.payload or {}).get("works") or [])
    return FeedItem(d.id, d.kind, d.status, d.title, d.summary, d.rationale, works, d.research_session_id,
                    session_title, d.run_id, d.review_note, d.result_ref, d.created_at, d.reviewed_at)


def get_item(item_id: int) -> FeedItem:
    with session_scope() as s:
        d = s.get(DiscoveryItem, item_id)
        if d is None:
            raise NotFoundError(f"Discovery item {item_id} not found")
        title = s.get(ResearchSession, d.research_session_id).title if d.research_session_id else None
        return _item(d, title)


# --- Editorial decisions ------------------------------------------------------------------------


def _undecided(s, item_id: int) -> DiscoveryItem:
    d = s.get(DiscoveryItem, item_id)
    if d is None:
        raise NotFoundError(f"Discovery item {item_id} not found")
    if d.status not in (DiscoveryStatus.CANDIDATE.value, DiscoveryStatus.UNDER_REVIEW.value):
        raise RuleViolation(f"This candidate was already {d.status.replace('_', ' ')}.")
    return d


@requires("editorial.decide")
def approve(item_id: int, *, research_session_id: int | None = None, note: str | None = None) -> FeedItem:
    """Approve a candidate. For a new source, ``research_session_id`` also registers the work to
    that session, exactly as the catalogue returned it (provenance names the Discovery search)."""
    with session_scope() as s:
        d = _undecided(s, item_id)
        kind, works = d.kind, list((d.payload or {}).get("works") or [])
    result_ref = None
    if research_session_id is not None:
        if kind != DiscoveryKind.SOURCE.value or not works:
            raise RuleViolation("Only a new-source candidate can be added to a research session.")
        work = works[0]
        if work.get("is_retracted"):
            raise RuleViolation("This work is retracted and cannot be registered.")
        reg = source_service.register_candidate(research_session_id, _candidate(work),
                                                f"Discovery: {work.get('query') or 'nightly search'}")
        result_ref = f"source:{reg.source_id}"
    actor = current_actor()
    with session_scope() as s:
        d = _undecided(s, item_id)
        d.status, d.reviewed_at, d.reviewed_by = DiscoveryStatus.APPROVED.value, datetime.now(timezone.utc), actor.user_id
        d.review_note, d.result_ref = (note or "").strip() or None, result_ref
        audit.record(s, "discovery.approved", "discovery_item", d.id,
                     {"kind": d.kind, "research_session_id": research_session_id, "result_ref": result_ref,
                      "note": d.review_note})
    return get_item(item_id)


@requires("editorial.decide")
def reject(item_id: int, *, note: str | None = None) -> FeedItem:
    actor = current_actor()
    with session_scope() as s:
        d = _undecided(s, item_id)
        d.status, d.reviewed_at, d.reviewed_by = DiscoveryStatus.REJECTED.value, datetime.now(timezone.utc), actor.user_id
        d.review_note = (note or "").strip() or None
        audit.record(s, "discovery.rejected", "discovery_item", d.id, {"kind": d.kind, "note": d.review_note})
    return get_item(item_id)
