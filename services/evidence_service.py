"""Evidence, claims, links and verification (spec §05, §07.6–7.8).

The verification rules here are the core of "evidence before confidence":
- ``supported`` requires at least one supporting link whose evidence has a locator,
  and is refused while contradicting evidence is linked (that is ``disputed``).
- ``disputed`` requires evidence on both sides; ``contradicted`` requires
  contradicting evidence; ``pending_review`` requires at least one link.
- Linking contradicting evidence to a ``supported`` claim returns it to ``pending_review``
  (confidence cleared, audited): a claim never stays verified past a new contradiction.
- Confidence other than ``unassessed`` requires a written rationale.
Every change is audited. Evidence is never deleted because a claim changes.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import func, select

from core.database import session_scope
from core.enums import ClaimOrigin, ClaimStatus, EvidenceRelationship
from core.exceptions import ResearchRoomError
from core.models import Citation, Claim, ClaimEvidence, Evidence, SessionSource, Source
from core.access import require, requires
from repositories import audit_repository as audit
from schemas.evidence import (
    CitationItem,
    ClaimDetail,
    ClaimInput,
    EvidenceInput,
    EvidenceItem,
    LinkInput,
    LinkItem,
    SourceClassificationInput,
    SourceItem,
    VerificationInput,
)
from services.citation_service import CITATION_STYLE, citation_for_evidence
from services.research_service import NotFoundError

SUPPORTING = (EvidenceRelationship.SUPPORTS.value, EvidenceRelationship.PARTIALLY_SUPPORTS.value)
CONTRADICTING = (EvidenceRelationship.CONTRADICTS.value,)
# Verification outcomes that are editorial decisions (need the editor role or higher).
EDITORIAL_STATUSES = {ClaimStatus.SUPPORTED.value, ClaimStatus.DISPUTED.value, ClaimStatus.CONTRADICTED.value}


class RuleViolation(ResearchRoomError):
    """A request that would break an evidence rule. The message is safe to display."""

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


def _require(session, model, pk, label):
    obj = session.get(model, pk)
    if obj is None:
        raise NotFoundError(f"{label} {pk} not found")
    return obj


def _source_in_session(session, source_id: int, research_session_id: int) -> bool:
    return session.scalar(
        select(func.count()).select_from(SessionSource).where(
            SessionSource.source_id == source_id,
            SessionSource.research_session_id == research_session_id,
        )
    ) > 0


# --- Sources ----------------------------------------------------------------------


def session_source_items(research_session_id: int) -> list[SourceItem]:
    with session_scope() as s:
        counts = (select(Evidence.source_id, func.count().label("n"))
                  .group_by(Evidence.source_id).subquery())
        rows = s.execute(
            select(Source, func.coalesce(counts.c.n, 0))
            .join(SessionSource, SessionSource.source_id == Source.id)
            .outerjoin(counts, counts.c.source_id == Source.id)
            .where(SessionSource.research_session_id == research_session_id)
            .order_by(SessionSource.created_at.desc(), SessionSource.id.desc())
        ).all()
        return [SourceItem(src.id, src.title, src.author, src.publisher, src.publication_date,
                           src.source_type, src.access_status, src.source_url, src.archive_reference,
                           src.doi, src.provenance_notes, n) for src, n in rows]


@requires("research.write")
def classify_source(data: SourceClassificationInput) -> None:
    with session_scope() as s:
        src = _require(s, Source, data.source_id, "Source")
        before = {"source_type": src.source_type, "access_status": src.access_status}
        src.source_type = data.source_type.value
        src.access_status = data.access_status.value
        audit.record(s, "source.classified", "source", src.id,
                     {"before": before, "after": {"source_type": src.source_type,
                                                  "access_status": src.access_status},
                      "note": data.note})


# --- Evidence ---------------------------------------------------------------------


def _evidence_item(ev: Evidence, src: Source) -> EvidenceItem:
    return EvidenceItem(ev.id, src.id, src.title, src.access_status, ev.excerpt, ev.locator_type,
                        ev.locator_value, ev.evidence_type, ev.notes, ev.created_at,
                        source_retracted="RETRACTED" in (src.provenance_notes or ""),
                        document_chunk_id=ev.document_chunk_id)


@requires("research.write")
def add_evidence(data: EvidenceInput) -> int:
    with session_scope() as s:
        src = _require(s, Source, data.source_id, "Source")
        if not _source_in_session(s, src.id, data.research_session_id):
            raise RuleViolation("Evidence can only be recorded from a source registered to this research.")
        ev = Evidence(source_id=src.id, captured_in_session_id=data.research_session_id,
                      excerpt=data.excerpt, locator_type=data.locator_type.value,
                      locator_value=data.locator_value, evidence_type=data.evidence_type, notes=data.notes,
                      document_chunk_id=data.document_chunk_id)
        s.add(ev)
        s.flush()
        audit.record(s, "evidence.created", "evidence", ev.id,
                     {"source_id": src.id, "research_session_id": data.research_session_id,
                      "locator": f"{ev.locator_type}:{ev.locator_value}",
                      "document_chunk_id": ev.document_chunk_id})
        return ev.id


def session_evidence(research_session_id: int) -> list[EvidenceItem]:
    """Evidence from any source registered to the session."""
    with session_scope() as s:
        rows = s.execute(
            select(Evidence, Source)
            .join(Source, Source.id == Evidence.source_id)
            .join(SessionSource, SessionSource.source_id == Source.id)
            .where(SessionSource.research_session_id == research_session_id)
            .order_by(Evidence.created_at.desc(), Evidence.id.desc())
        ).all()
        return [_evidence_item(ev, src) for ev, src in rows]


def get_evidence(evidence_id: int) -> EvidenceItem:
    with session_scope() as s:
        ev = _require(s, Evidence, evidence_id, "Evidence")
        return _evidence_item(ev, s.get(Source, ev.source_id))


# --- Claims -----------------------------------------------------------------------


@requires("research.write")
def create_claim(data: ClaimInput, *, origin: ClaimOrigin = ClaimOrigin.MANUAL,
                 ai_usage_log_id: int | None = None) -> int:
    with session_scope() as s:
        return create_claim_in(s, data, origin=origin, ai_usage_log_id=ai_usage_log_id)


def create_claim_in(s, data: ClaimInput, *, origin: ClaimOrigin = ClaimOrigin.MANUAL,
                    ai_usage_log_id: int | None = None) -> int:
    """``create_claim`` inside the caller's transaction. Callers check permissions."""
    claim = Claim(research_session_id=data.research_session_id, claim_text=data.claim_text,
                  claim_type=data.claim_type.value, origin=origin.value,
                  ai_usage_log_id=ai_usage_log_id)
    s.add(claim)
    s.flush()
    audit.record(s, "claim.created", "claim", claim.id,
                 {"research_session_id": data.research_session_id, "origin": origin.value})
    return claim.id


@requires("research.write")
def link_evidence(data: LinkInput) -> int:
    """Link a claim to evidence. Supporting links also create a citation."""
    with session_scope() as s:
        return link_evidence_in(s, data)


def link_evidence_in(s, data: LinkInput) -> int:
    """``link_evidence`` inside the caller's transaction, with the same rules. Callers check
    permissions."""
    claim = _require(s, Claim, data.claim_id, "Claim")
    ev = _require(s, Evidence, data.evidence_id, "Evidence")
    if not _source_in_session(s, ev.source_id, claim.research_session_id):
        raise RuleViolation("That evidence comes from a source not registered to this claim's research.")
    existing = s.scalars(select(ClaimEvidence).where(
        ClaimEvidence.claim_id == claim.id, ClaimEvidence.evidence_id == ev.id)).first()
    if existing is not None:
        raise RuleViolation("This evidence is already linked to the claim.")
    link = ClaimEvidence(claim_id=claim.id, evidence_id=ev.id,
                         relationship_type=data.relationship.value, reviewer_notes=data.reviewer_notes)
    s.add(link)
    s.flush()
    if data.relationship.value in SUPPORTING:
        src = s.get(Source, ev.source_id)
        locator, text = citation_for_evidence(src, ev)
        s.add(Citation(claim_id=claim.id, source_id=src.id, evidence_id=ev.id, locator=locator,
                       citation_text=text, citation_style=CITATION_STYLE))
    claim.updated_at = datetime.now(timezone.utc)
    audit.record(s, "claim.evidence_linked", "claim", claim.id,
                 {"evidence_id": ev.id, "relationship": data.relationship.value,
                  "reviewer_notes": data.reviewer_notes})
    if data.relationship.value in CONTRADICTING and claim.verification_status == ClaimStatus.SUPPORTED.value:
        # A supported claim can't stay "verified" once contradicting evidence is linked (CR-01).
        # It goes back to review; an editor then decides disputed, contradicted or otherwise.
        before = {"status": claim.verification_status, "confidence": claim.confidence_level}
        claim.verification_status = ClaimStatus.PENDING_REVIEW.value
        claim.confidence_level = "unassessed"
        claim.confidence_rationale = None
        audit.record(s, "claim.verification_reset", "claim", claim.id,
                     {"before": before, "after": {"status": claim.verification_status},
                      "reason": "Contradicting evidence was linked to a supported claim.",
                      "evidence_id": ev.id})
    return link.id


def _verification_problem(claim: Claim, links: list[ClaimEvidence], evidence: dict[int, Evidence],
                          status: ClaimStatus) -> str | None:
    supporting = [l for l in links if l.relationship_type in SUPPORTING]
    supporting_with_locator = [l for l in supporting if evidence[l.evidence_id].locator_value]
    contradicting = [l for l in links if l.relationship_type in CONTRADICTING]
    if status == ClaimStatus.SUPPORTED:
        if not supporting_with_locator:
            return "A claim can be marked supported only with supporting evidence that has an exact locator."
        if contradicting:
            return ("Contradicting evidence is linked to this claim. Mark it disputed (both accounts preserved) "
                    "or contradicted — a contradiction cannot be hidden behind 'supported'.")
    if status == ClaimStatus.DISPUTED and not (supporting and contradicting):
        return "Disputed needs evidence on both sides: at least one supporting and one contradicting link."
    if status == ClaimStatus.CONTRADICTED and not contradicting:
        return "Contradicted needs at least one contradicting evidence link."
    if status == ClaimStatus.PENDING_REVIEW and not links:
        return "Link at least one piece of evidence before sending a claim for review."
    return None


@requires("research.write")
def set_verification(data: VerificationInput) -> None:
    if data.status.value in EDITORIAL_STATUSES:
        require("editorial.decide")  # human editorial judgement (spec ADR-009)
    with session_scope() as s:
        claim = _require(s, Claim, data.claim_id, "Claim")
        links = list(s.scalars(select(ClaimEvidence).where(ClaimEvidence.claim_id == claim.id)))
        evidence = {e.id: e for e in s.scalars(
            select(Evidence).where(Evidence.id.in_([l.evidence_id for l in links])))} if links else {}
        problem = _verification_problem(claim, links, evidence, data.status)
        if problem:
            raise RuleViolation(problem)
        before = {"status": claim.verification_status, "confidence": claim.confidence_level}
        claim.verification_status = data.status.value
        claim.confidence_level = data.confidence.value
        claim.confidence_rationale = data.rationale
        audit.record(s, "claim.verification_set", "claim", claim.id,
                     {"before": before, "after": {"status": data.status.value,
                                                  "confidence": data.confidence.value},
                      "rationale": data.rationale})


# --- Claim views ------------------------------------------------------------------


def session_claims(research_session_id: int, statuses: list[str] | None = None) -> list[ClaimDetail]:
    with session_scope() as s:
        stmt = select(Claim).where(Claim.research_session_id == research_session_id)
        if statuses:
            stmt = stmt.where(Claim.verification_status.in_(statuses))
        claims = list(s.scalars(stmt.order_by(Claim.created_at.desc(), Claim.id.desc())))
        return _claim_details(s, claims)


def get_claim(claim_id: int) -> ClaimDetail:
    with session_scope() as s:
        return _claim_details(s, [_require(s, Claim, claim_id, "Claim")])[0]


def _claim_details(s, claims: list[Claim]) -> list[ClaimDetail]:
    ids = [c.id for c in claims]
    links: dict[int, list[LinkItem]] = defaultdict(list)
    citations: dict[int, list[CitationItem]] = defaultdict(list)
    if ids:
        for link, ev, src in s.execute(
            select(ClaimEvidence, Evidence, Source)
            .join(Evidence, Evidence.id == ClaimEvidence.evidence_id)
            .join(Source, Source.id == Evidence.source_id)
            .where(ClaimEvidence.claim_id.in_(ids))
            .order_by(ClaimEvidence.id)
        ).all():
            links[link.claim_id].append(LinkItem(link.id, link.relationship_type, link.reviewer_notes,
                                                 _evidence_item(ev, src), link.ai_assessment,
                                                 link.ai_assessed_at))
        for c in s.scalars(select(Citation).where(Citation.claim_id.in_(ids)).order_by(Citation.id)):
            citations[c.claim_id].append(CitationItem(c.id, c.source_id, c.evidence_id, c.locator,
                                                      c.citation_text))
    return [
        ClaimDetail(c.id, c.research_session_id, c.claim_text, c.claim_type, c.verification_status,
                    c.confidence_level, c.confidence_rationale, c.origin,
                    tuple(links[c.id]), tuple(citations[c.id]))
        for c in claims
    ]


# --- Corrections (Milestone 7, CF-10) ---------------------------------------------------


@requires("research.write")
def unlink_evidence(link_id: int, reason: str) -> None:
    """Remove a claim–evidence link (the evidence itself is kept).

    Refused when the claim's current status would no longer satisfy the evidence
    rules — change the status first, so a claim is never left 'supported' without support.
    """
    if not reason or len(reason.strip()) < 3:
        raise RuleViolation("Give a reason for removing this link.")
    with session_scope() as s:
        link = _require(s, ClaimEvidence, link_id, "Link")
        claim = s.get(Claim, link.claim_id)
        remaining = list(s.scalars(select(ClaimEvidence).where(
            ClaimEvidence.claim_id == claim.id, ClaimEvidence.id != link.id)))
        evidence = {e.id: e for e in s.scalars(
            select(Evidence).where(Evidence.id.in_([l.evidence_id for l in remaining])))} if remaining else {}
        problem = _verification_problem(claim, remaining, evidence, ClaimStatus(claim.verification_status))
        if problem:
            raise RuleViolation(
                f"Removing this link would leave the claim marked "
                f"“{claim.verification_status.replace('_', ' ')}” without the evidence that status requires. "
                "Change the claim's status first.")
        for c in s.scalars(select(Citation).where(Citation.claim_id == claim.id,
                                                  Citation.evidence_id == link.evidence_id)):
            s.delete(c)
        audit.record(s, "claim.evidence_unlinked", "claim", claim.id,
                     {"evidence_id": link.evidence_id, "relationship": link.relationship_type,
                      "reviewer_notes": link.reviewer_notes, "ai_assessment": link.ai_assessment,
                      "reason": reason.strip()})
        s.delete(link)
        claim.updated_at = datetime.now(timezone.utc)


REVIEWED_STATUSES = {ClaimStatus.SUPPORTED.value, ClaimStatus.DISPUTED.value,
                     ClaimStatus.CONTRADICTED.value, ClaimStatus.PENDING_REVIEW.value}


@requires("research.write")
def edit_claim_text(claim_id: int, new_text: str, reason: str) -> bool:
    """Change a claim's wording. Returns True if its verification was reset.

    The evidence was judged against the old wording, so a reviewed claim goes back
    to pending review (or unsupported when nothing is linked) with confidence cleared.
    """
    new_text = (new_text or "").strip()
    if not 10 <= len(new_text) <= 2000:
        raise RuleViolation("A claim must be between 10 and 2,000 characters.")
    if not reason or len(reason.strip()) < 3:
        raise RuleViolation("Give a reason for editing the claim.")
    with session_scope() as s:
        claim = _require(s, Claim, claim_id, "Claim")
        if new_text == claim.claim_text:
            return False
        has_links = s.scalar(select(func.count()).select_from(ClaimEvidence)
                             .where(ClaimEvidence.claim_id == claim.id)) > 0
        before = {"text": claim.claim_text, "status": claim.verification_status,
                  "confidence": claim.confidence_level}
        claim.claim_text = new_text
        reset = claim.verification_status in REVIEWED_STATUSES
        if reset:
            claim.verification_status = (ClaimStatus.PENDING_REVIEW if has_links else ClaimStatus.UNSUPPORTED).value
            claim.confidence_level = "unassessed"
            claim.confidence_rationale = None
        audit.record(s, "claim.text_edited", "claim", claim.id,
                     {"before": before, "after": {"text": new_text, "status": claim.verification_status},
                      "reason": reason.strip(), "verification_reset": reset})
        return reset
