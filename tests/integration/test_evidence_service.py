"""Evidence rules: the core guarantees of the Evidence Centre."""

import pytest
from pydantic import ValidationError

from core.database import session_scope
from core.models import AuditLog, Citation, Evidence
from integrations.sources.openalex import normalize_work
from schemas.evidence import (
    MAX_EXCERPT_CHARS,
    ClaimInput,
    EvidenceInput,
    LinkInput,
    SourceClassificationInput,
    VerificationInput,
)
from schemas.research import ResearchInput
from services import evidence_service as ev_svc
from services import research_service, source_service
from services.evidence_service import RuleViolation
from tests.fixtures.openalex import work


@pytest.fixture
def ctx(migrated_db):
    """A session with two registered sources (one inspected) and helpers."""
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did monsoons shape trade?"))
    src1 = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    src2 = source_service.register_candidate(sid, normalize_work(work(2)), "q").source_id
    ev_svc.classify_source(SourceClassificationInput(source_id=src1, source_type="primary",
                                                     access_status="full_text_accessible", note="Read the PDF"))

    def evidence(source_id=src1, locator="42", excerpt="Ships left Calicut in late August each year."):
        return ev_svc.add_evidence(EvidenceInput(source_id=source_id, research_session_id=sid, excerpt=excerpt,
                                                 locator_type="page", locator_value=locator))

    def claim(text="Ships left Calicut in late August."):
        return ev_svc.create_claim(ClaimInput(research_session_id=sid, claim_text=text))

    def link(claim_id, evidence_id, rel="supports", notes=None):
        return ev_svc.link_evidence(LinkInput(claim_id=claim_id, evidence_id=evidence_id,
                                              relationship=rel, reviewer_notes=notes))

    def verify(claim_id, status, confidence="unassessed", rationale=None):
        ev_svc.set_verification(VerificationInput(claim_id=claim_id, status=status,
                                                  confidence=confidence, rationale=rationale))

    return type("Ctx", (), dict(sid=sid, src1=src1, src2=src2, evidence=staticmethod(evidence),
                                claim=staticmethod(claim), link=staticmethod(link), verify=staticmethod(verify)))


def test_classification_is_audited(ctx):
    [item] = [s for s in ev_svc.session_source_items(ctx.sid) if s.id == ctx.src1]
    assert (item.source_type, item.access_status) == ("primary", "full_text_accessible")
    with session_scope() as s:
        entry = s.query(AuditLog).filter_by(action="source.classified").one()
        assert entry.details["before"]["access_status"] == "metadata_available"
        assert entry.details["note"] == "Read the PDF"


def test_evidence_requires_registered_source_and_limits(ctx):
    other = research_service.create_session(ResearchInput(title="Other", research_question="Another question?"))
    with pytest.raises(RuleViolation):
        ev_svc.add_evidence(EvidenceInput(source_id=ctx.src1, research_session_id=other,
                                          excerpt="A long enough excerpt.", locator_type="page", locator_value="1"))
    with pytest.raises(ValidationError):
        EvidenceInput(source_id=1, research_session_id=1, excerpt="x" * (MAX_EXCERPT_CHARS + 1),
                      locator_type="page", locator_value="1")
    with pytest.raises(ValidationError):
        EvidenceInput(source_id=1, research_session_id=1, excerpt="A long enough excerpt.",
                      locator_type="page", locator_value="")


def test_supporting_link_creates_citation_from_metadata(ctx):
    c, e = ctx.claim(), ctx.evidence()
    ctx.link(c, e)
    detail = ev_svc.get_claim(c)
    [cit] = detail.citations
    assert cit.evidence_id == e and cit.locator == "p. 42"
    assert "Test work 1" in cit.citation_text and "https://doi.org/10.1234/example.1" in cit.citation_text
    assert "p. 42" in cit.citation_text


def test_contextual_link_creates_no_citation(ctx):
    c, e = ctx.claim(), ctx.evidence()
    ctx.link(c, e, "contextualizes")
    assert ev_svc.get_claim(c).citations == ()


def test_duplicate_link_refused(ctx):
    c, e = ctx.claim(), ctx.evidence()
    ctx.link(c, e)
    with pytest.raises(RuleViolation):
        ctx.link(c, e, "contextualizes")


def test_contradiction_requires_point_of_disagreement():
    with pytest.raises(ValidationError):
        LinkInput(claim_id=1, evidence_id=1, relationship="contradicts")


def test_cannot_mark_supported_without_evidence(ctx):
    c = ctx.claim()
    with pytest.raises(RuleViolation, match="supporting evidence"):
        ctx.verify(c, "supported")
    ctx.link(c, ctx.evidence(), "contextualizes")
    with pytest.raises(RuleViolation):
        ctx.verify(c, "supported")


def test_supported_with_evidence_and_rationale(ctx):
    c = ctx.claim()
    ctx.link(c, ctx.evidence())
    ctx.verify(c, "supported", "medium", "One primary source with an exact page.")
    detail = ev_svc.get_claim(c)
    assert (detail.verification_status, detail.confidence_level) == ("supported", "medium")


def test_contradiction_cannot_be_hidden_behind_supported(ctx):
    c = ctx.claim()
    ctx.link(c, ctx.evidence())
    ctx.link(c, ctx.evidence(source_id=ctx.src2, excerpt="Ships left in early October, not August."),
             "contradicts", "Departure month differs: August vs October")
    with pytest.raises(RuleViolation, match="disputed"):
        ctx.verify(c, "supported", "low", "x")
    ctx.verify(c, "disputed", "low", "Two sources disagree on the month.")
    assert ev_svc.get_claim(c).verification_status == "disputed"


def test_contradicting_link_returns_supported_claim_to_review(ctx):
    """CR-01: a claim verified as supported can't stay 'verified' once contradicting evidence
    is linked. It goes back to review with confidence cleared, and the reset is audited."""
    from services import dossier_service

    c = ctx.claim()
    ctx.link(c, ctx.evidence())
    ctx.verify(c, "supported", "medium", "One primary source with an exact page.")
    contra = ctx.evidence(source_id=ctx.src2, excerpt="Ships left in early October, not August.")
    ctx.link(c, contra, "contradicts", "Departure month differs: August vs October")

    detail = ev_svc.get_claim(c)
    assert (detail.verification_status, detail.confidence_level) == ("pending_review", "unassessed")
    assert ev_svc.session_claims(ctx.sid, ["supported"]) == []
    with session_scope() as s:
        entry = s.query(AuditLog).filter_by(action="claim.verification_reset").one()
        assert entry.details["before"] == {"status": "supported", "confidence": "medium"}
        assert entry.details["evidence_id"] == contra
    markdown = dossier_service.build_markdown(ctx.sid)
    verified = markdown.split("## Verified claims")[1].split("\n## ")[0]
    open_section = markdown.split("## Open claims — not verified")[1].split("\n## ")[0]
    assert "Ships left Calicut in late August." not in verified
    assert "Ships left Calicut in late August." in open_section


def test_other_links_leave_a_supported_claim_alone(ctx):
    c = ctx.claim()
    ctx.link(c, ctx.evidence())
    ctx.verify(c, "supported", "medium", "One primary source with an exact page.")
    ctx.link(c, ctx.evidence(locator="43", excerpt="The fleet sailed with the August winds."))
    ctx.link(c, ctx.evidence(locator="44", excerpt="Calicut was a major port."), "contextualizes")
    assert ev_svc.get_claim(c).verification_status == "supported"


def test_contradicting_link_on_unverified_or_disputed_claim_keeps_its_status(ctx):
    pending, disputed = ctx.claim(), ctx.claim("Ships left Calicut in late August, per the log.")
    for c in (pending, disputed):
        ctx.link(c, ctx.evidence())
    ctx.verify(pending, "pending_review")
    ctx.link(disputed, ctx.evidence(source_id=ctx.src2, excerpt="Ships left in October."),
             "contradicts", "Month differs")
    ctx.verify(disputed, "disputed", "low", "Two sources disagree on the month.")
    ctx.link(pending, ctx.evidence(source_id=ctx.src2, locator="9", excerpt="Ships left in September."),
             "contradicts", "Month differs")
    ctx.link(disputed, ctx.evidence(source_id=ctx.src2, locator="10", excerpt="Ships left in November."),
             "contradicts", "Month differs again")
    assert ev_svc.get_claim(pending).verification_status == "pending_review"
    assert ev_svc.get_claim(disputed).verification_status == "disputed"


def test_disputed_needs_both_sides_and_contradicted_needs_contradiction(ctx):
    c = ctx.claim()
    ctx.link(c, ctx.evidence())
    with pytest.raises(RuleViolation, match="both sides"):
        ctx.verify(c, "disputed")
    with pytest.raises(RuleViolation, match="contradicting"):
        ctx.verify(c, "contradicted")


def test_pending_review_needs_a_link_and_withdrawn_always_allowed(ctx):
    c = ctx.claim()
    with pytest.raises(RuleViolation):
        ctx.verify(c, "pending_review")
    ctx.verify(c, "withdrawn")
    assert ev_svc.get_claim(c).verification_status == "withdrawn"


def test_evidence_survives_withdrawal_and_cross_session_link_refused(ctx):
    c, e = ctx.claim(), ctx.evidence()
    ctx.link(c, e)
    ctx.verify(c, "withdrawn")
    with session_scope() as s:
        assert s.get(Evidence, e) is not None and s.query(Citation).count() == 1
    other = research_service.create_session(ResearchInput(title="Other", research_question="Another question?"))
    foreign_claim = ev_svc.create_claim(ClaimInput(research_session_id=other, claim_text="A claim elsewhere."))
    with pytest.raises(RuleViolation):
        ctx.link(foreign_claim, e)


def test_session_views(ctx):
    e = ctx.evidence()
    c = ctx.claim()
    ctx.link(c, e)
    [item] = ev_svc.session_evidence(ctx.sid)
    assert item.id == e and item.source_access_status == "full_text_accessible"
    [detail] = ev_svc.session_claims(ctx.sid)
    assert detail.links[0].evidence.locator_value == "42"
    assert ev_svc.session_claims(ctx.sid, ["supported"]) == []
    actions = []
    with session_scope() as s:
        actions = [a.action for a in s.query(AuditLog).order_by(AuditLog.id)]
    assert {"evidence.created", "claim.created", "claim.evidence_linked"} <= set(actions)
