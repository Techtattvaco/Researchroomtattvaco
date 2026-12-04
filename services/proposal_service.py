"""Agent proposals: agents suggest, people decide (AI-native Phase 0).

A proposal is stored as *unreviewed*. Approving it performs the same action a person
would take by hand, through the same permission-checked service, and records who approved it:

- source   → ``source_service.register_candidate`` (Scout)
- evidence → ``document_service.evidence_from_chunk``: the quote is re-checked verbatim
  against the passage and the locator comes from the passage (Reader, Phase 3)
- claim    → ``evidence_service.create_claim`` + ``link_evidence``: created AI-extracted and
  *pending review*, never verified (Analyst, Phase 3)
- contradiction → recorded as a known conflict between two pieces of evidence for the
  editor to resolve; nothing else changes (Analyst, Phase 3)
- dossier_section → an editor (``editorial.decide``) accepts narrative for the dossier. Every
  sentence must cite claims that are *supported* now; re-checked on approval (Writer, Phase 5) Rejecting keeps
the proposal and the reason, so the agent's work stays auditable.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from core.access import PermissionDeniedError, current_actor, requires
from core.database import session_scope
from core.enums import (AgentProposalKind, AgentProposalStatus, ClaimOrigin, ClaimStatus, ClaimType,
                        EvidenceRelationship)
from core.models import AgentProposal, AgentRun, Claim, ResearchSession
from integrations.sources.base import SourceCandidate
from repositories import audit_repository as audit
from schemas.evidence import ClaimInput, LinkInput
from services import evidence_service, source_service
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


def _session_evidence_map(research_session_id: int) -> dict:
    return {e.id: e for e in evidence_service.session_evidence(research_session_id)}


def _check_basis(evidence_map: dict, evidence_id: int, basis: str, *, claim: bool = True) -> None:
    """A claim's basis must be verbatim and long enough to show what the claim rests on (CR-03).
    A contradiction's bases only need to be verbatim: they point at the conflicting details."""
    from services.ai_assist_service import basis_in_excerpt, basis_problem

    ev = evidence_map.get(evidence_id)
    if ev is None:
        raise RuleViolation(f"Evidence {evidence_id} is not recorded in this research session.")
    problem = (basis_problem(basis, ev.excerpt) if claim else
               None if basis_in_excerpt(basis, ev.excerpt) else "it is not words copied exactly from the excerpt")
    if problem:
        raise RuleViolation(f"The basis for evidence {evidence_id} can't be used: {problem}.")


@requires("research.write")
def propose_claim(run_id: int, research_session_id: int, claim_text: str, claim_type: str,
                  links: list[dict], rationale: str) -> ProposalView:
    """Called by the Analyst: a claim and the recorded evidence it rests on.

    Each link: {evidence_id, relationship, basis}. Every basis must be verbatim from that
    evidence's excerpt and long enough to show what the claim rests on (``basis_problem``),
    and at least one link must support (fully or partly) the claim.
    """
    claim_text, rationale = " ".join((claim_text or "").split()), (rationale or "").strip()
    try:
        ClaimInput(research_session_id=research_session_id, claim_text=claim_text, claim_type=claim_type)
        links = [{**link, "relationship": EvidenceRelationship(link["relationship"]).value} for link in links]
    except (ValidationError, ValueError, KeyError) as exc:
        raise RuleViolation(f"Invalid claim: {exc.__class__.__name__}. Claims are 10-2000 characters; "
                            "relationship is supports, partially_supports, contextualizes or contradicts.") from None
    if not rationale:
        raise RuleViolation("A proposal needs a reason.")
    if not links:
        raise RuleViolation("A claim needs at least one piece of evidence.")
    evidence = _session_evidence_map(research_session_id)
    clean, seen = [], set()
    for link in links:
        relationship = EvidenceRelationship(link["relationship"])  # checked above
        if link["evidence_id"] in seen:
            raise RuleViolation(f"Evidence {link['evidence_id']} is listed twice.")
        seen.add(link["evidence_id"])
        _check_basis(evidence, link["evidence_id"], link["basis"])
        clean.append({"evidence_id": link["evidence_id"], "relationship": relationship.value,
                      "basis": link["basis"].strip()[:500]})
    if not any(c["relationship"] in ("supports", "partially_supports") for c in clean):
        raise RuleViolation("At least one piece of evidence must support the claim (fully or partly).")
    key = claim_text.lower()
    with session_scope() as s:
        if s.get(AgentRun, run_id) is None:
            raise NotFoundError(f"Agent run {run_id} not found")
        for existing in s.scalars(select(AgentProposal).where(
                AgentProposal.research_session_id == research_session_id,
                AgentProposal.kind == AgentProposalKind.CLAIM.value,
                AgentProposal.status == AgentProposalStatus.UNREVIEWED.value)):
            if (existing.payload or {}).get("claim_text", "").lower() == key:
                return _view(existing)
        p = AgentProposal(run_id=run_id, research_session_id=research_session_id, kind=AgentProposalKind.CLAIM.value,
                          title=claim_text[:1000], rationale=rationale[:4000],
                          payload={"claim_text": claim_text, "claim_type": ClaimType(claim_type).value,
                                   "links": clean})
        s.add(p)
        s.flush()
        audit.record(s, "agent.proposal_created", "agent_proposal", p.id,
                     {"run_id": run_id, "kind": p.kind, "evidence_ids": sorted(seen)})
        return _view(p)


@requires("research.write")
def propose_contradiction(run_id: int, research_session_id: int, evidence_a: int, basis_a: str,
                          evidence_b: int, basis_b: str, explanation: str) -> ProposalView:
    """Called by the Analyst: two recorded pieces of evidence that disagree, with verbatim bases."""
    explanation = (explanation or "").strip()
    if not explanation:
        raise RuleViolation("Explain what the two pieces of evidence disagree about.")
    if evidence_a == evidence_b:
        raise RuleViolation("A contradiction needs two different pieces of evidence.")
    evidence = _session_evidence_map(research_session_id)
    _check_basis(evidence, evidence_a, basis_a, claim=False)
    _check_basis(evidence, evidence_b, basis_b, claim=False)
    pair = sorted([evidence_a, evidence_b])
    with session_scope() as s:
        if s.get(AgentRun, run_id) is None:
            raise NotFoundError(f"Agent run {run_id} not found")
        for existing in s.scalars(select(AgentProposal).where(
                AgentProposal.research_session_id == research_session_id,
                AgentProposal.kind == AgentProposalKind.CONTRADICTION.value,
                AgentProposal.status.in_([AgentProposalStatus.UNREVIEWED.value, AgentProposalStatus.APPROVED.value]))):
            if sorted((existing.payload or {}).get("evidence_ids", [])) == pair:
                return _view(existing)
        a, b = evidence[evidence_a], evidence[evidence_b]
        p = AgentProposal(
            run_id=run_id, research_session_id=research_session_id, kind=AgentProposalKind.CONTRADICTION.value,
            title=f"{a.source_title[:150]} vs {b.source_title[:150]}"[:1000], rationale=explanation[:4000],
            payload={"evidence_ids": [evidence_a, evidence_b],
                     "sides": [{"evidence_id": evidence_a, "basis": basis_a.strip()[:500], "source_title": a.source_title},
                               {"evidence_id": evidence_b, "basis": basis_b.strip()[:500], "source_title": b.source_title}]})
        s.add(p)
        s.flush()
        audit.record(s, "agent.proposal_created", "agent_proposal", p.id,
                     {"run_id": run_id, "kind": p.kind, "evidence_ids": pair})
        return _view(p)


MAX_SECTION_SENTENCES = 12
SENTENCE_CHARS = (10, 500)


def supported_claims(research_session_id: int) -> dict[int, str]:
    """{claim id: text} for the session's claims verified as supported."""
    return {c.id: c.claim_text for c in evidence_service.session_claims(research_session_id, ["supported"])}


def _clean_sentences(research_session_id: int, sentences: list[dict]) -> list[dict]:
    if not 1 <= len(sentences) <= MAX_SECTION_SENTENCES:
        raise RuleViolation(f"A section has 1 to {MAX_SECTION_SENTENCES} sentences.")
    supported = supported_claims(research_session_id)
    clean = []
    for i, sentence in enumerate(sentences, start=1):
        text = " ".join(str(sentence.get("text", "")).split())
        ids = list(dict.fromkeys(int(c) for c in sentence.get("claim_ids") or []))
        if not SENTENCE_CHARS[0] <= len(text) <= SENTENCE_CHARS[1]:
            raise RuleViolation(f"Sentence {i} must be {SENTENCE_CHARS[0]}-{SENTENCE_CHARS[1]} characters.")
        if not ids:
            raise RuleViolation(f"Sentence {i} cites no claim. Every sentence must cite at least one verified claim.")
        unverified = [c for c in ids if c not in supported]
        if unverified:
            raise RuleViolation(f"Sentence {i} cites claim(s) {unverified}, which are not verified as supported "
                                "in this research. Cite only verified claims.")
        clean.append({"text": text, "claim_ids": ids})
    return clean


@requires("research.write")
def propose_dossier_section(run_id: int, research_session_id: int, heading: str, sentences: list[dict],
                            rationale: str) -> ProposalView:
    """Called by the Writer: a short narrative section, every sentence citing supported claims."""
    heading, rationale = " ".join((heading or "").split()), (rationale or "").strip()
    if not 3 <= len(heading) <= 120:
        raise RuleViolation("A section heading is 3-120 characters.")
    if not rationale:
        raise RuleViolation("A proposal needs a reason.")
    clean = _clean_sentences(research_session_id, sentences)
    with session_scope() as s:
        if s.get(AgentRun, run_id) is None:
            raise NotFoundError(f"Agent run {run_id} not found")
        for existing in s.scalars(select(AgentProposal).where(
                AgentProposal.research_session_id == research_session_id,
                AgentProposal.kind == AgentProposalKind.DOSSIER_SECTION.value,
                AgentProposal.status == AgentProposalStatus.UNREVIEWED.value)):
            if (existing.payload or {}).get("heading", "").lower() == heading.lower():
                raise RuleViolation(f"A section headed {heading!r} is already waiting for review.")
        p = AgentProposal(run_id=run_id, research_session_id=research_session_id,
                          kind=AgentProposalKind.DOSSIER_SECTION.value, title=heading, rationale=rationale[:4000],
                          payload={"heading": heading, "sentences": clean})
        s.add(p)
        s.flush()
        audit.record(s, "agent.proposal_created", "agent_proposal", p.id,
                     {"run_id": run_id, "kind": p.kind,
                      "claim_ids": sorted({c for x in clean for c in x["claim_ids"]})})
        return _view(p)


def approved_dossier_sections(research_session_id: int) -> list[ProposalView]:
    """Narrative sections an editor accepted for the dossier, oldest first."""
    with session_scope() as s:
        rows = s.scalars(select(AgentProposal).where(
            AgentProposal.research_session_id == research_session_id,
            AgentProposal.kind == AgentProposalKind.DOSSIER_SECTION.value,
            AgentProposal.status == AgentProposalStatus.APPROVED.value).order_by(AgentProposal.reviewed_at,
                                                                                 AgentProposal.id))
        return [_view(p) for p in rows]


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
    elif kind == AgentProposalKind.CLAIM.value:
        ref, details = _apply_claim(session_id, payload, agent, run_id)
    elif kind == AgentProposalKind.DOSSIER_SECTION.value:
        actor = current_actor()
        if not actor.can("editorial.decide"):
            raise PermissionDeniedError("editorial.decide", actor.role)  # accepting dossier text is editorial
        _clean_sentences(session_id, payload.get("sentences", []))  # every claim must still be supported
        ref, details = f"dossier_section:{proposal_id}", {"heading": payload.get("heading")}
    elif kind == AgentProposalKind.CONTRADICTION.value:
        # Acknowledged as a known conflict; the evidence and any claims are left as they are.
        ref, details = "contradiction:acknowledged", {"evidence_ids": payload.get("evidence_ids", [])}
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


def _apply_claim(session_id: int, payload: dict, agent: str, run_id: int) -> tuple[str, dict]:
    """Create the claim (AI-extracted, pending review) and link its evidence, re-checking bases."""
    evidence = _session_evidence_map(session_id)
    for link in payload["links"]:
        _check_basis(evidence, link["evidence_id"], link["basis"])
    claim_id = evidence_service.create_claim(
        ClaimInput(research_session_id=session_id, claim_text=payload["claim_text"],
                   claim_type=ClaimType(payload["claim_type"])),
        origin=ClaimOrigin.AI_EXTRACTED)
    for link in payload["links"]:
        evidence_service.link_evidence(LinkInput(
            claim_id=claim_id, evidence_id=link["evidence_id"], relationship=EvidenceRelationship(link["relationship"]),
            reviewer_notes=f"Agent-proposed ({agent}, run {run_id}). Basis in excerpt: “{link['basis']}”."[:2000]))
    with session_scope() as s:
        claim = s.get(Claim, claim_id)
        claim.verification_status = ClaimStatus.PENDING_REVIEW.value
    return f"claim:{claim_id}", {"claim_id": claim_id}
