"""AI assistance for evidence work. Everything here is advisory and labelled.

- ``extract_claims`` proposes candidates from one excerpt. Each candidate's quoted
  basis is checked against the excerpt (``basis_problem``): a basis that is not found
  verbatim (possible fabrication), or that is too short to show what the claim rests on, is
  flagged and such candidates can't be imported.
- A basis must be at least ``MIN_BASIS_WORDS`` words, unless it is a whole sentence of the
  excerpt or the whole excerpt (CR-03). The same rule applies to the Analyst's proposals.
- ``import_candidates`` creates the chosen claims as AI-extracted, *pending
  review*, linked to the excerpt. A person must still verify them.
- ``check_support`` stores a second opinion on a claim–evidence link. It never
  changes the link or the claim status.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

from core.database import session_scope
from core.enums import ClaimOrigin, ClaimStatus, ClaimType, EvidenceRelationship
from core.models import Claim, ClaimEvidence
from core.access import requires
from prompts import CLAIM_EXTRACTION, EVIDENCE_SUPPORT
from prompts.claim_extraction import CandidateClaim
from repositories import audit_repository as audit
from schemas.evidence import ClaimInput, LinkInput
from services import evidence_service
from services.citation_service import locator_text
from services.llm_service import LLMService
from services.research_service import NotFoundError, get_session


@dataclass(frozen=True)
class CandidateView:
    candidate: CandidateClaim
    basis_found: bool


@dataclass(frozen=True)
class ExtractionResult:
    evidence_id: int
    candidates: tuple[CandidateView, ...]
    usage_log_id: int
    model: str


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    text = text.replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


MIN_BASIS_WORDS = 8
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def basis_in_excerpt(basis: str, excerpt: str) -> bool:
    """True when the quoted basis occurs in the excerpt (ignoring case, spacing, quote style).

    A trailing ellipsis or punctuation in the basis is tolerated.
    """
    b = _normalise(basis).strip(' ."\'…').rstrip(".")
    return bool(b) and b in _normalise(excerpt)


def _trimmed(text: str) -> str:
    return _normalise(text).strip(' ."\'…!?;:,')


def basis_problem(basis: str, excerpt: str) -> str | None:
    """Why a quoted basis can't support an AI claim, or None when it can.

    It must be copied from the excerpt, and long enough to show what the claim rests on: at
    least ``MIN_BASIS_WORDS`` words, or a whole sentence of the excerpt, or the whole excerpt
    (a short excerpt or sentence can't give more)."""
    if not basis_in_excerpt(basis, excerpt):
        return "its quoted basis is not words copied exactly from the excerpt"
    b = _trimmed(basis)
    if len(b.split()) >= MIN_BASIS_WORDS:
        return None
    whole = {_trimmed(excerpt), *(_trimmed(x) for x in _SENTENCE_END.split(_normalise(excerpt)))}
    if b in whole:
        return None
    return (f"its quoted basis is too short (at least {MIN_BASIS_WORDS} words, or a whole sentence "
            "of the excerpt, are needed to show what the claim rests on)")


@requires("research.write")
def extract_claims(evidence_id: int, llm: LLMService | None = None) -> ExtractionResult:
    ev = evidence_service.get_evidence(evidence_id)
    session_id = _session_for_evidence(evidence_id)
    question = get_session(session_id).research_question if session_id else "Not specified"
    run = (llm or LLMService()).run(
        CLAIM_EXTRACTION, operation="claim_extraction", research_session_id=session_id,
        question=question, source_title=ev.source_title,
        locator=locator_text(ev.locator_type, ev.locator_value) or "not recorded",
        excerpt=ev.excerpt,
    )
    return ExtractionResult(
        evidence_id,
        tuple(CandidateView(c, basis_problem(c.excerpt_basis, ev.excerpt) is None) for c in run.output.claims),
        run.usage_log_id,
        run.model,
    )


def _session_for_evidence(evidence_id: int) -> int | None:
    from core.models import Evidence

    with session_scope() as s:
        ev = s.get(Evidence, evidence_id)
        return ev.captured_in_session_id if ev else None


@requires("research.write")
def import_candidates(research_session_id: int, evidence_id: int,
                      candidates: list[CandidateClaim], usage_log_id: int) -> list[int]:
    created = []
    for c in candidates:
        claim_id = evidence_service.create_claim(
            ClaimInput(research_session_id=research_session_id, claim_text=c.claim_text,
                       claim_type=ClaimType(c.claim_type)),
            origin=ClaimOrigin.AI_EXTRACTED, ai_usage_log_id=usage_log_id,
        )
        note = f"AI-extracted. Basis in excerpt: “{c.excerpt_basis}”."
        if c.is_opinion:
            note += " The excerpt presents this as the author's view."
        if c.uncertainty_note:
            note += f" Uncertainty: {c.uncertainty_note}"
        evidence_service.link_evidence(LinkInput(
            claim_id=claim_id, evidence_id=evidence_id,
            relationship=EvidenceRelationship(c.relationship), reviewer_notes=note[:2000],
        ))
        with session_scope() as s:
            claim = s.get(Claim, claim_id)
            claim.verification_status = ClaimStatus.PENDING_REVIEW.value
            audit.record(s, "claim.ai_imported", "claim", claim_id,
                         {"evidence_id": evidence_id, "ai_usage_log_id": usage_log_id})
        created.append(claim_id)
    return created


@requires("research.write")
def check_support(link_id: int, llm: LLMService | None = None) -> dict:
    with session_scope() as s:
        link = s.get(ClaimEvidence, link_id)
        if link is None:
            raise NotFoundError(f"Link {link_id} not found")
        claim = s.get(Claim, link.claim_id)
        claim_text, session_id, evidence_id = claim.claim_text, claim.research_session_id, link.evidence_id
    ev = evidence_service.get_evidence(evidence_id)
    run = (llm or LLMService()).run(
        EVIDENCE_SUPPORT, operation="evidence_support", research_session_id=session_id,
        claim=claim_text, source_title=ev.source_title,
        locator=locator_text(ev.locator_type, ev.locator_value) or "not recorded", excerpt=ev.excerpt,
    )
    assessment = {**run.output.model_dump(), "model": run.model,
                  "prompt": f"{EVIDENCE_SUPPORT.name} v{EVIDENCE_SUPPORT.version}"}
    with session_scope() as s:
        link = s.get(ClaimEvidence, link_id)
        link.ai_assessment = assessment
        link.ai_usage_log_id = run.usage_log_id
        link.ai_assessed_at = datetime.now(timezone.utc)
        audit.record(s, "claim.ai_support_checked", "claim", link.claim_id,
                     {"link_id": link_id, "assessment": assessment["assessment"]})
    return assessment
