"""AI assistance for evidence work. Everything here is advisory and labelled.

- ``extract_claims`` proposes candidates from one excerpt. Each candidate's quoted
  basis is checked against the excerpt (``basis_problem``): a basis that is not found
  verbatim (possible fabrication), or that is too short to show what the claim rests on, is
  flagged and such candidates can't be imported.
- A basis must be at least ``MIN_BASIS_WORDS`` words, unless it is a whole sentence of the
  excerpt or the whole excerpt (CR-03). The same rule applies to the Analyst's proposals.
- The suggestions are stored (``AIClaimSuggestion``) when the model returns them (CR-04).
- ``import_suggestions`` creates the chosen ones, by suggestion id and position, as
  AI-extracted, *pending review*, linked to the excerpt, in one transaction. The claim text
  comes from the stored suggestion, never from the browser; the basis is checked again here
  against the excerpt as it is now; each candidate can be imported once. A person must still
  verify the claims.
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
from core.models import AIClaimSuggestion, Claim, ClaimEvidence, Evidence
from core.access import current_actor, requires
from prompts import CLAIM_EXTRACTION, EVIDENCE_SUPPORT
from prompts.claim_extraction import CandidateClaim
from repositories import audit_repository as audit
from schemas.evidence import ClaimInput, LinkInput
from services import evidence_service
from services.citation_service import locator_text
from services.llm_service import LLMService
from services.research_service import NotFoundError, get_session
from services import rate_limit_service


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
    suggestion_id: int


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
    rate_limit_service.count(rate_limit_service.AI)  # P0 T12: per-person rate limit
    run = (llm or LLMService()).run(
        CLAIM_EXTRACTION, operation="claim_extraction", research_session_id=session_id,
        question=question, source_title=ev.source_title,
        locator=locator_text(ev.locator_type, ev.locator_value) or "not recorded",
        excerpt=ev.excerpt,
    )
    views = tuple(CandidateView(c, basis_problem(c.excerpt_basis, ev.excerpt) is None) for c in run.output.claims)
    actor = current_actor()
    with session_scope() as s:
        suggestion = AIClaimSuggestion(evidence_id=evidence_id, research_session_id=session_id,
                                       ai_usage_log_id=run.usage_log_id,
                                       created_by=actor.user_id if actor else None,
                                       candidates=[c.model_dump() for c in run.output.claims], imported=[])
        s.add(suggestion)
        s.flush()
        suggestion_id = suggestion.id
    return ExtractionResult(evidence_id, views, run.usage_log_id, run.model, suggestion_id)


def _session_for_evidence(evidence_id: int) -> int | None:
    from core.models import Evidence

    with session_scope() as s:
        ev = s.get(Evidence, evidence_id)
        return ev.captured_in_session_id if ev else None


MAX_IMPORT = 20


@requires("research.write")
def import_suggestions(research_session_id: int, suggestion_id: int, indices: list[int], *,
                       evidence_id: int | None = None) -> list[int]:
    """Import chosen AI suggestions (by position) as pending-review AI-extracted claims.

    All or nothing: one transaction, so a refused candidate leaves nothing half-imported.
    ``evidence_id``, when given (the API's path), must be the excerpt the suggestions came from."""
    get_session(research_session_id)  # exists and visible to the caller
    chosen = sorted(set(indices))
    if not chosen or len(chosen) > MAX_IMPORT:
        raise evidence_service.RuleViolation(f"Choose between 1 and {MAX_IMPORT} suggestions to import.")
    with session_scope() as s:
        suggestion = s.get(AIClaimSuggestion, suggestion_id)
        if suggestion is None:
            raise NotFoundError(f"Suggestion {suggestion_id} not found")
        if suggestion.research_session_id not in (None, research_session_id):
            raise evidence_service.RuleViolation("These suggestions belong to another research session.")
        if evidence_id is not None and evidence_id != suggestion.evidence_id:
            raise evidence_service.RuleViolation("These suggestions were made for a different excerpt.")
        ev = s.get(Evidence, suggestion.evidence_id)
        if ev is None:
            raise NotFoundError(f"Evidence {suggestion.evidence_id} not found")
        stored = list(suggestion.candidates or [])
        done = set(suggestion.imported or [])
        created = []
        for i in chosen:
            if not 0 <= i < len(stored):
                raise evidence_service.RuleViolation(f"There is no suggestion number {i + 1}.")
            if i in done:
                raise evidence_service.RuleViolation(f"Suggestion {i + 1} has already been imported.")
            c = CandidateClaim(**stored[i])
            problem = basis_problem(c.excerpt_basis, ev.excerpt)
            if problem:
                raise evidence_service.RuleViolation(f"“{c.claim_text[:80]}” can't be imported: {problem}.")
            claim_id = evidence_service.create_claim_in(
                s, ClaimInput(research_session_id=research_session_id, claim_text=c.claim_text,
                              claim_type=ClaimType(c.claim_type)),
                origin=ClaimOrigin.AI_EXTRACTED, ai_usage_log_id=suggestion.ai_usage_log_id)
            note = f"AI-extracted. Basis in excerpt: “{c.excerpt_basis}”."
            if c.is_opinion:
                note += " The excerpt presents this as the author's view."
            if c.uncertainty_note:
                note += f" Uncertainty: {c.uncertainty_note}"
            evidence_service.link_evidence_in(s, LinkInput(
                claim_id=claim_id, evidence_id=ev.id,
                relationship=EvidenceRelationship(c.relationship), reviewer_notes=note[:2000]))
            s.get(Claim, claim_id).verification_status = ClaimStatus.PENDING_REVIEW.value
            audit.record(s, "claim.ai_imported", "claim", claim_id,
                         {"evidence_id": ev.id, "ai_usage_log_id": suggestion.ai_usage_log_id,
                          "suggestion_id": suggestion.id, "position": i})
            created.append(claim_id)
        suggestion.imported = sorted(done | set(chosen))  # reassigned so the JSON change is saved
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
    rate_limit_service.count(rate_limit_service.AI)  # P0 T12: per-person rate limit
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
