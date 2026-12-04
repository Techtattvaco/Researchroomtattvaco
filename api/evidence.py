"""HTTP API for the rest of the Evidence Centre (AI-native Phase 5, step 5): claims and their
verification, evidence entered by hand or from a passage, AI claim extraction and support checks,
source classification and quality, shared origins, and the citation audit.

Every endpoint runs as the signed-in person (``acting_as``). Permission and evidence rules live in
the services: for example ``set_verification`` requires an editor for supported, disputed and
contradicted, and a claim can only be supported with located supporting evidence.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from api.auth import current_request_actor
from core.access import Actor, acting_as
from core.enums import (AccessStatus, ClaimStatus, ClaimType, ConfidenceLevel, EvidenceRelationship, LocatorType,
                        SourceDependencyType, SourceType)
from prompts.claim_extraction import CandidateClaim
from schemas.evidence import ClaimInput, EvidenceInput, LinkInput, SourceClassificationInput, VerificationInput
from services import (ai_assist_service, document_service, evidence_service, research_service,
                      source_quality_service)
from services.citation_audit_service import audit_session
from services.evidence_service import RuleViolation
from services.source_quality_service import DependencyInput, QualityInput

PREFIX = "/api/v1"
router = APIRouter(prefix=PREFIX, tags=["evidence"])
person = Depends(current_request_actor)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewClaim(_Body):
    claim_text: str = Field(min_length=10, max_length=2000)
    claim_type: ClaimType = ClaimType.FACTUAL


class NewLink(_Body):
    evidence_id: int
    relationship: EvidenceRelationship
    reviewer_notes: str | None = Field(default=None, max_length=2000)


class Reason(_Body):
    reason: str = Field(min_length=3, max_length=2000)


class Verification(_Body):
    status: ClaimStatus
    confidence: ConfidenceLevel
    rationale: str | None = Field(default=None, max_length=4000)


class NewText(_Body):
    new_text: str = Field(min_length=10, max_length=2000)
    reason: str = Field(min_length=3, max_length=2000)


class NewEvidence(_Body):
    source_id: int
    excerpt: str
    locator_type: LocatorType
    locator_value: str
    notes: str | None = None


class PassageEvidence(_Body):
    excerpt: str
    notes: str | None = None


class ImportClaims(_Body):
    """Claims are imported by stored suggestion and position (CR-04). ``usage_log_id`` and
    ``candidates`` are the old, browser-supplied form: still accepted as fields so an out-of-date
    page gets a clear message instead of a validation error, but never used."""
    suggestion_id: int | None = None
    indices: list[int] = Field(default_factory=list, max_length=20)
    usage_log_id: int | None = None
    candidates: list[CandidateClaim] | None = None


class Classification(_Body):
    source_type: SourceType
    access_status: AccessStatus
    note: str = Field(min_length=3, max_length=2000)


class Quality(_Body):
    source_id: int
    authority: int
    methodology: int
    relevance: int
    corroboration: int
    context: int
    rationale: str


class Dependency(_Body):
    source_id: int
    depends_on_source_id: int
    dependency_type: SourceDependencyType
    notes: str | None = None


# --- Claims ---------------------------------------------------------------------------------------


@router.post("/research/sessions/{session_id}/claims", status_code=201)
def create_claim(session_id: int, body: NewClaim, actor: Actor = person):
    with acting_as(actor):
        cid = evidence_service.create_claim(ClaimInput(research_session_id=session_id, claim_text=body.claim_text,
                                                       claim_type=body.claim_type))
        return evidence_service.get_claim(cid)


@router.post("/claims/{claim_id}/links", status_code=201)
def link_evidence(claim_id: int, body: NewLink, actor: Actor = person):
    with acting_as(actor):
        evidence_service.link_evidence(LinkInput(claim_id=claim_id, evidence_id=body.evidence_id,
                                                 relationship=body.relationship, reviewer_notes=body.reviewer_notes))
        return evidence_service.get_claim(claim_id)


@router.post("/claim-links/{link_id}/unlink")
def unlink_evidence(link_id: int, body: Reason, actor: Actor = person) -> dict:
    with acting_as(actor):
        evidence_service.unlink_evidence(link_id, body.reason)
        return {"ok": True}


@router.post("/claims/{claim_id}/verification")
def set_verification(claim_id: int, body: Verification, actor: Actor = person):
    with acting_as(actor):
        evidence_service.set_verification(VerificationInput(claim_id=claim_id, status=body.status,
                                                            confidence=body.confidence, rationale=body.rationale))
        return evidence_service.get_claim(claim_id)


@router.post("/claims/{claim_id}/text")
def edit_claim_text(claim_id: int, body: NewText, actor: Actor = person) -> dict:
    with acting_as(actor):
        reset = evidence_service.edit_claim_text(claim_id, body.new_text, body.reason)
        return {"verification_reset": reset, "claim": evidence_service.get_claim(claim_id)}


@router.post("/claim-links/{link_id}/support-check")
def support_check(link_id: int, actor: Actor = person) -> dict:
    """An AI second opinion on whether the evidence supports the claim. Changes nothing else."""
    with acting_as(actor):
        return ai_assist_service.check_support(link_id)


# --- Evidence -------------------------------------------------------------------------------------


@router.post("/research/sessions/{session_id}/evidence", status_code=201)
def add_evidence(session_id: int, body: NewEvidence, actor: Actor = person) -> dict:
    with acting_as(actor):
        eid = evidence_service.add_evidence(EvidenceInput(
            source_id=body.source_id, research_session_id=session_id, excerpt=body.excerpt,
            locator_type=body.locator_type, locator_value=body.locator_value, notes=body.notes))
        return {"id": eid}


@router.post("/research/sessions/{session_id}/passages/{chunk_id}/evidence", status_code=201)
def evidence_from_passage(session_id: int, chunk_id: int, body: PassageEvidence, actor: Actor = person) -> dict:
    with acting_as(actor):
        return {"id": document_service.evidence_from_chunk(session_id, chunk_id, body.excerpt, body.notes)}


@router.post("/evidence/{evidence_id}/extract-claims")
def extract_claims(evidence_id: int, actor: Actor = person) -> dict:
    """AI-suggested claims from one excerpt. Nothing is stored until imported."""
    with acting_as(actor):
        result = ai_assist_service.extract_claims(evidence_id)
        return {"suggestion_id": result.suggestion_id, "usage_log_id": result.usage_log_id, "model": result.model,
                "candidates": [{**c.candidate.model_dump(), "basis_found": c.basis_found, "index": i}
                               for i, c in enumerate(result.candidates)]}


@router.post("/research/sessions/{session_id}/evidence/{evidence_id}/import-claims", status_code=201)
def import_claims(session_id: int, evidence_id: int, body: ImportClaims, actor: Actor = person) -> dict:
    if body.suggestion_id is None:
        raise RuleViolation("This page is out of date: AI claims are now imported from the stored suggestions. "
                            "Reload the page and ask for suggestions again.")
    with acting_as(actor):
        return {"claim_ids": ai_assist_service.import_suggestions(session_id, body.suggestion_id, body.indices,
                                                                  evidence_id=evidence_id)}


# --- Sources: classification, quality, shared origins --------------------------------------------


@router.get("/research/sessions/{session_id}/source-items")
def source_items(session_id: int, actor: Actor = person) -> dict:
    with acting_as(actor):
        research_service.get_session(session_id)
        items = evidence_service.session_source_items(session_id)
        quality = source_quality_service.latest_quality([i.id for i in items])
        return {"sources": [{**i.__dict__, "quality": quality.get(i.id)} for i in items],
                "dependencies": source_quality_service.session_dependencies(session_id)}


@router.post("/sources/{source_id}/classification")
def classify_source(source_id: int, body: Classification, actor: Actor = person) -> dict:
    with acting_as(actor):
        evidence_service.classify_source(SourceClassificationInput(source_id=source_id, source_type=body.source_type,
                                                                   access_status=body.access_status, note=body.note))
        return {"ok": True}


@router.post("/research/sessions/{session_id}/quality", status_code=201)
def assess_quality(session_id: int, body: Quality, actor: Actor = person):
    with acting_as(actor):
        return source_quality_service.assess_quality(QualityInput(research_session_id=session_id,
                                                                  **body.model_dump()))


@router.post("/research/sessions/{session_id}/dependencies", status_code=201)
def add_dependency(session_id: int, body: Dependency, actor: Actor = person) -> dict:
    with acting_as(actor):
        research_service.get_session(session_id)
        return {"id": source_quality_service.add_dependency(DependencyInput(**body.model_dump()))}


@router.post("/dependencies/{dependency_id}/remove")
def remove_dependency(dependency_id: int, body: Reason, actor: Actor = person) -> dict:
    with acting_as(actor):
        source_quality_service.remove_dependency(dependency_id, body.reason)
        return {"ok": True}


# --- Citation audit and research gaps -------------------------------------------------------------


@router.get("/research/sessions/{session_id}/audit")
def citation_audit(session_id: int, actor: Actor = person) -> dict:
    with acting_as(actor):
        research_service.get_session(session_id)
        report = audit_session(session_id)
        plan = research_service.latest_plan(session_id)
        accepted = plan and plan.review_status == "accepted"
        claims = evidence_service.session_claims(session_id)
        return {"report": report, "passed": report.passed,
                "gaps": {"uncertainties": (plan.plan.get("known_uncertainties") or []) if accepted else [],
                         "supporting_questions": (plan.plan.get("supporting_questions") or []) if accepted else [],
                         "claims_without_evidence": [{"id": c.id, "text": c.claim_text} for c in claims if not c.links]}}
