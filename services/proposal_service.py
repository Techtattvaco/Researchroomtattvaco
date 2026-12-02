"""Agent proposals: agents suggest, people decide (AI-native Phase 0).

A proposal is stored as *unreviewed*. Approving it performs the same action a person
would take by hand, through the same permission-checked service, and records who approved it:

- source   → ``source_service.register_candidate`` (Scout)
- evidence → ``document_service.evidence_from_chunk``: the quote is re-checked verbatim
  against the passage and the locator comes from the passage (Reader, Phase 3) Rejecting keeps
the proposal and the reason, so the agent's work stays auditable.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from core.access import current_actor, requires
from core.database import session_scope
from core.enums import AgentProposalKind, AgentProposalStatus
from core.models import AgentProposal, AgentRun, ResearchSession
from integrations.sources.base import SourceCandidate
from repositories import audit_repository as audit
from services import source_service
from services.evidence_service import RuleViolation
from services.research_service import NotFoundError


@dataclass(frozen=True)
class ProposalView:
    id: int
    run_id: int
    research_session_id: int | None
    kind: str
    status: str
    title: str
    rationale: str
    payload: dict[str, Any]
    reviewed_by: int | None
    reviewed_at: datetime | None
    review_note: str | None
    result_ref: str | None
    created_at: datetime


def _view(p: AgentProposal) -> ProposalView:
    return ProposalView(p.id, p.run_id, p.research_session_id, p.kind, p.status, p.title, p.rationale,
                        dict(p.payload or {}), p.reviewed_by, p.reviewed_at, p.review_note, p.result_ref,
                        p.created_at)


def candidate_payload(candidate: SourceCandidate, query: str) -> dict[str, Any]:
    data = dataclasses.asdict(candidate)
    data["authors"] = list(candidate.authors)
    return {"candidate": data, "query": query}


def _candidate_from(payload: dict[str, Any]) -> tuple[SourceCandidate, str]:
    data = dict(payload["candidate"])
    data["authors"] = tuple(data.get("authors") or ())
    return SourceCandidate(**data), payload.get("query", "")


@requires("research.write")
def propose_source(run_id: int, research_session_id: int, candidate: SourceCandidate, query: str,
                   rationale: str) -> ProposalView:
    """Called by an agent's tool. Idempotent per (session, source) while unreviewed."""
    rationale = (rationale or "").strip()
    if not rationale:
        raise RuleViolation("A proposal needs a reason.")
    with session_scope() as s:
        if s.get(AgentRun, run_id) is None:
            raise NotFoundError(f"Agent run {run_id} not found")
        if s.get(ResearchSession, research_session_id) is None:
            raise NotFoundError(f"Research session {research_session_id} not found")
        for existing in s.scalars(select(AgentProposal).where(
                AgentProposal.research_session_id == research_session_id,
                AgentProposal.kind == AgentProposalKind.SOURCE.value,
                AgentProposal.status == AgentProposalStatus.UNREVIEWED.value)):
            c = (existing.payload or {}).get("candidate", {})
            if (c.get("provider"), c.get("external_id")) == (candidate.provider, candidate.external_id):
                return _view(existing)
        p = AgentProposal(run_id=run_id, research_session_id=research_session_id,
                          kind=AgentProposalKind.SOURCE.value, title=candidate.title[:1000],
                          rationale=rationale[:4000], payload=candidate_payload(candidate, query))
        s.add(p)
        s.flush()
        audit.record(s, "agent.proposal_created", "agent_proposal", p.id,
                     {"run_id": run_id, "kind": p.kind, "external_id": candidate.external_id})
        return _view(p)


@requires("research.write")
def propose_evidence(run_id: int, research_session_id: int, chunk_id: int, excerpt: str,
                     rationale: str) -> ProposalView:
    """Called by the Reader's tool: a verbatim quote from a passage of a session document.

    Checked now (so the agent hears about problems) and again on approval: the passage must
    belong to a document of a source registered to the session, and the quote must appear in it.
    Idempotent per (session, passage, quote) while unreviewed.
    """
    from services import document_service

    rationale, excerpt = (rationale or "").strip(), (excerpt or "").strip()
    if not rationale:
        raise RuleViolation("A proposal needs a reason.")
    passage = document_service.session_passage(research_session_id, chunk_id)
    document_service.check_verbatim(excerpt, passage.text)
    locator_type, locator_value = passage.locator
    key = document_service.normalise_quote(excerpt)
    with session_scope() as s:
        if s.get(AgentRun, run_id) is None:
            raise NotFoundError(f"Agent run {run_id} not found")
        for existing in s.scalars(select(AgentProposal).where(
                AgentProposal.research_session_id == research_session_id,
                AgentProposal.kind == AgentProposalKind.EVIDENCE.value,
                AgentProposal.status == AgentProposalStatus.UNREVIEWED.value)):
            data = existing.payload or {}
            if data.get("chunk_id") == chunk_id and document_service.normalise_quote(data.get("excerpt", "")) == key:
                return _view(existing)
        p = AgentProposal(
            run_id=run_id, research_session_id=research_session_id, kind=AgentProposalKind.EVIDENCE.value,
            title=f"{passage.source_title[:300]}, {locator_type} {locator_value}"[:1000], rationale=rationale[:4000],
            payload={"chunk_id": chunk_id, "excerpt": excerpt, "document_id": passage.document_id,
                     "source_id": passage.source_id, "source_title": passage.source_title,
                     "locator_type": locator_type, "locator_value": locator_value})
        s.add(p)
        s.flush()
        audit.record(s, "agent.proposal_created", "agent_proposal", p.id,
                     {"run_id": run_id, "kind": p.kind, "chunk_id": chunk_id})
        return _view(p)


def list_proposals(research_session_id: int | None = None, status: AgentProposalStatus | None = None,
                   run_id: int | None = None, limit: int = 200) -> list[ProposalView]:
    if current_actor() is None:
        return []
    with session_scope() as s:
        stmt = select(AgentProposal).order_by(AgentProposal.created_at.desc(), AgentProposal.id.desc())
        if research_session_id is not None:
            stmt = stmt.where(AgentProposal.research_session_id == research_session_id)
        if status is not None:
            stmt = stmt.where(AgentProposal.status == status.value)
        if run_id is not None:
            stmt = stmt.where(AgentProposal.run_id == run_id)
        return [_view(p) for p in s.scalars(stmt.limit(min(limit, 1000)))]


def _pending(s, proposal_id: int) -> AgentProposal:
    p = s.get(AgentProposal, proposal_id)
    if p is None:
        raise NotFoundError(f"Proposal {proposal_id} not found")
    if p.status != AgentProposalStatus.UNREVIEWED.value:
        raise RuleViolation(f"This proposal was already {p.status}.")
    return p


@requires("research.write")
def approve(proposal_id: int, note: str | None = None) -> ProposalView:
    """Apply the proposal as the approving person. For a source: register it to the session."""
    with session_scope() as s:
        p = _pending(s, proposal_id)
        kind, session_id, payload, run_id = p.kind, p.research_session_id, dict(p.payload or {}), p.run_id
        agent = s.get(AgentRun, run_id).agent if s.get(AgentRun, run_id) else "agent"
    if session_id is None:
        raise RuleViolation("This proposal is not attached to a research session.")
    if kind == AgentProposalKind.SOURCE.value:
        candidate, query = _candidate_from(payload)
        result = source_service.register_candidate(session_id, candidate, f"{query} (agent-proposed)")
        ref, details = f"source:{result.source_id}", {"source_id": result.source_id}
    elif kind == AgentProposalKind.EVIDENCE.value:
        from services import document_service

        with session_scope() as s:
            rationale = s.get(AgentProposal, proposal_id).rationale
        evidence_id = document_service.evidence_from_chunk(
            session_id, payload["chunk_id"], payload["excerpt"],
            notes=f"Agent-proposed ({agent}, run {run_id}): {rationale}"[:2000])
        ref, details = f"evidence:{evidence_id}", {"evidence_id": evidence_id}
    else:
        raise RuleViolation(f"Proposals of kind {kind!r} cannot be applied yet.")
    with session_scope() as s:
        p = _pending(s, proposal_id)
        p.status = AgentProposalStatus.APPROVED.value
        p.reviewed_by, p.reviewed_at = current_actor().user_id, datetime.now(timezone.utc)
        p.review_note, p.result_ref = (note or None), ref
        audit.record(s, "agent.proposal_approved", "agent_proposal", p.id, {"run_id": p.run_id, **details})
        return _view(p)


@requires("research.write")
def reject(proposal_id: int, note: str | None = None) -> ProposalView:
    with session_scope() as s:
        p = _pending(s, proposal_id)
        p.status = AgentProposalStatus.REJECTED.value
        p.reviewed_by, p.reviewed_at = current_actor().user_id, datetime.now(timezone.utc)
        p.review_note = (note or "").strip()[:2000] or None
        audit.record(s, "agent.proposal_rejected", "agent_proposal", p.id, {"run_id": p.run_id})
        return _view(p)
