"""AI-assisted extraction/support checks (fake LLM), citation audit and dossier."""

import pytest

from config import load_settings
from core.database import session_scope
from core.models import AuditLog, Claim, Dossier
from integrations.llm import LLMResult, LLMUsage
from prompts.claim_extraction import CandidateClaim, ClaimExtractionOutput
from prompts.evidence_support import SupportAssessment
from schemas.evidence import (
    ClaimInput,
    EvidenceInput,
    LinkInput,
    SourceClassificationInput,
    VerificationInput,
)
from schemas.research import ResearchInput
from services import ai_assist_service as ai
from services import dossier_service
from services import evidence_service as ev_svc
from services import research_service, source_service
from services.ai_assist_service import basis_in_excerpt
from services.evidence_service import RuleViolation
from services.citation_audit_service import audit_session
from services.llm_service import LLMService
from integrations.sources.openalex import normalize_work
from tests.fixtures.openalex import work

EXCERPT = "Ships reportedly left Calicut in late August, after the south-west monsoon eased."


class Fake:
    provider = "fake"

    def __init__(self, output):
        self.output = output

    def generate_structured(self, **kw):
        self.kw = kw
        return LLMResult(self.output, "fake-model", "r", LLMUsage(10, 20, 30), 5)


@pytest.fixture
def setup(monkeypatch, migrated_db):
    monkeypatch.setenv("OPENAI_MODEL", "fake-model")
    settings = load_settings()
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did monsoons shape trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    e = ev_svc.add_evidence(EvidenceInput(source_id=src, research_session_id=sid, excerpt=EXCERPT,
                                          locator_type="page", locator_value="12"))
    return sid, src, e, (lambda out: LLMService(Fake(out), settings))


def cand(text, basis, rel="supports"):
    return CandidateClaim(claim_text=text, claim_type="factual", is_opinion=False, relationship=rel,
                          excerpt_basis=basis, uncertainty_note="reportedly")


@pytest.mark.parametrize("basis,found", [
    ("left Calicut in late August", True),
    ("LEFT  calicut in late august…", True),
    ("Ships reportedly left Calicut", True),
    ("left Calicut in early September", False),
    ("", False),
])
def test_basis_in_excerpt(basis, found):
    assert basis_in_excerpt(basis, EXCERPT) is found


@pytest.mark.parametrize("basis,ok", [
    ("Ships reportedly left Calicut in late August, after the south-west monsoon", True),   # 11 words
    ("Ships reportedly left Calicut in late August, after the", True),                     # 8 words
    ("reportedly left Calicut in late August", False),                                     # CR-03: too short
    ("August", False),                                                                     # one word
    ("left Calicut in early September after the monsoon eased", False),                    # not verbatim
])
def test_basis_must_be_verbatim_and_long_enough(basis, ok):
    from services.ai_assist_service import basis_problem

    assert (basis_problem(basis, EXCERPT) is None) is ok


def test_a_whole_short_sentence_or_excerpt_is_enough():
    from services.ai_assist_service import basis_problem

    excerpt = "The port closed in 1662. Ships moved north to Cochin after the Dutch arrived there."
    assert basis_problem("The port closed in 1662.", excerpt) is None          # whole sentence, 5 words
    assert basis_problem("The port closed", excerpt) is not None               # part of it
    assert basis_problem("Pepper was traded.", "Pepper was traded.") is None   # whole excerpt


def test_extract_does_not_offer_a_claim_with_a_short_basis(setup):
    sid, _, e, llm = setup
    result = ai.extract_claims(e, llm(ClaimExtractionOutput(claims=[cand("Ships left in August.", "late August")])))
    assert [c.basis_found for c in result.candidates] == [False]


def test_extract_flags_unfounded_basis(setup):
    sid, _, e, llm = setup
    out = ClaimExtractionOutput(claims=[
        cand("Ships reportedly left Calicut in late August.", "Ships reportedly left Calicut in late August, after the south-west monsoon"),
        cand("Ships carried pepper.", "carried pepper to Lisbon"),  # not in excerpt → fabricated basis
    ])
    result = ai.extract_claims(e, llm(out))
    assert [c.basis_found for c in result.candidates] == [True, False]
    assert result.usage_log_id


def test_import_creates_pending_ai_claims_linked_to_evidence(setup):
    sid, _, e, llm = setup
    result = ai.extract_claims(e, llm(ClaimExtractionOutput(claims=[
        cand("Ships reportedly left Calicut in late August.", "Ships reportedly left Calicut in late August, after the south-west monsoon")])))
    [cid] = ai.import_suggestions(sid, result.suggestion_id, [0])
    detail = ev_svc.get_claim(cid)
    assert detail.origin == "ai_extracted" and detail.verification_status == "pending_review"
    assert detail.links[0].relationship == "supports"
    assert "Basis in excerpt" in detail.links[0].reviewer_notes and "reportedly" in detail.links[0].reviewer_notes
    assert len(detail.citations) == 1
    with session_scope() as s:
        assert s.get(Claim, cid).ai_usage_log_id == result.usage_log_id


def test_suggestions_are_stored_and_imported_only_from_storage(setup):
    """CR-04: claims come from the stored suggestion (not the caller), once each, all or nothing."""
    from core.models import AIClaimSuggestion

    sid, _, e, llm = setup
    good = "Ships reportedly left Calicut in late August, after the south-west monsoon"
    result = ai.extract_claims(e, llm(ClaimExtractionOutput(claims=[
        cand("Ships reportedly left Calicut in late August.", good),
        cand("Ships carried pepper.", "carried pepper to Lisbon")])))  # invented basis
    with session_scope() as s:
        stored = s.get(AIClaimSuggestion, result.suggestion_id)
        assert (stored.evidence_id, stored.research_session_id, stored.ai_usage_log_id) == (e, sid, result.usage_log_id)
        assert [c["claim_text"] for c in stored.candidates] == ["Ships reportedly left Calicut in late August.",
                                                               "Ships carried pepper."]
    with pytest.raises(RuleViolation, match="copied exactly"):
        ai.import_suggestions(sid, result.suggestion_id, [0, 1])
    assert ev_svc.session_claims(sid) == [], "a refused candidate leaves nothing half-imported"
    with pytest.raises(RuleViolation, match="no suggestion number"):
        ai.import_suggestions(sid, result.suggestion_id, [5])
    with pytest.raises(RuleViolation, match="different excerpt"):
        ai.import_suggestions(sid, result.suggestion_id, [0], evidence_id=e + 999)

    other = research_service.create_session(ResearchInput(title="Other", research_question="Another question?"))
    with pytest.raises(RuleViolation, match="another research session"):
        ai.import_suggestions(other, result.suggestion_id, [0])

    [cid] = ai.import_suggestions(sid, result.suggestion_id, [0])
    with pytest.raises(RuleViolation, match="already been imported"):
        ai.import_suggestions(sid, result.suggestion_id, [0])
    with session_scope() as s:
        entry = s.query(AuditLog).filter_by(action="claim.ai_imported").one()
        assert (entry.details["suggestion_id"], entry.details["position"]) == (result.suggestion_id, 0)
    assert ev_svc.get_claim(cid).claim_text == "Ships reportedly left Calicut in late August."


def test_support_check_is_advisory(setup):
    sid, _, e, llm = setup
    c = ev_svc.create_claim(ClaimInput(research_session_id=sid, claim_text="Ships left Calicut in August."))
    link = ev_svc.link_evidence(LinkInput(claim_id=c, evidence_id=e, relationship="supports"))
    out = SupportAssessment(assessment="partially_supports", rationale="Excerpt hedges with 'reportedly'.",
                            missing_context="")
    a = ai.check_support(link, llm(out))
    assert a["assessment"] == "partially_supports" and a["prompt"] == "evidence_support v1"
    detail = ev_svc.get_claim(c)
    assert detail.links[0].relationship == "supports", "AI never changes the recorded relationship"
    assert detail.verification_status == "unsupported", "AI never changes the claim status"
    assert detail.links[0].ai_assessment["rationale"].startswith("Excerpt hedges")


def _supported_claim(sid, e, text="Ships left Calicut in late August."):
    c = ev_svc.create_claim(ClaimInput(research_session_id=sid, claim_text=text))
    ev_svc.link_evidence(LinkInput(claim_id=c, evidence_id=e, relationship="supports"))
    ev_svc.set_verification(VerificationInput(claim_id=c, status="supported", confidence="medium",
                                              rationale="Page 12 states it."))
    return c


def test_audit_flags_uninspected_source_and_single_source(setup):
    sid, src, e, _ = setup
    _supported_claim(sid, e)
    report = audit_session(sid)
    codes = {i.code for i in report.issues}
    assert "source_not_inspected" in codes and "single_source" in codes
    assert report.passed, "warnings do not fail the audit"


def test_audit_critical_when_source_later_marked_inaccessible(setup):
    sid, src, e, _ = setup
    _supported_claim(sid, e)
    ev_svc.classify_source(SourceClassificationInput(source_id=src, source_type="secondary",
                                                     access_status="removed", note="Link is dead"))
    report = audit_session(sid)
    assert not report.passed
    assert [i.code for i in report.critical] == ["unreachable_source_only"]


def test_audit_reports_ai_disagreement(setup):
    sid, _, e, llm = setup
    c = _supported_claim(sid, e)
    link_id = ev_svc.get_claim(c).links[0].id
    ai.check_support(link_id, llm(SupportAssessment(assessment="insufficient", rationale="Too vague.",
                                                    missing_context="Year")))
    assert "ai_disagrees" in {i.code for i in audit_session(sid).issues}


def test_dossier_separates_verified_from_unverified(setup):
    sid, src, e, _ = setup
    ev_svc.classify_source(SourceClassificationInput(source_id=src, source_type="primary",
                                                     access_status="full_text_accessible", note="Checked"))
    _supported_claim(sid, e)
    ev_svc.create_claim(ClaimInput(research_session_id=sid, claim_text="Merchants feared the *monsoon* storms."))
    md = dossier_service.build_markdown(sid)

    verified = md.split("## Verified claims")[1].split("## Contradictions")[0]
    open_section = md.split("## Open claims — not verified")[1].split("## Research gaps")[0]
    assert "Ships left Calicut in late August." in verified
    assert "[^1]" in verified and "p. 12" in verified
    assert "Merchants feared" in open_section and "Merchants feared" not in verified
    assert "\\*monsoon\\*" in md, "user text is Markdown-escaped"
    assert "[^1]: " in md and "https://doi.org/10.1234/example.1" in md
    assert "No AI wrote this text" in md
    assert "critical issues outstanding" not in md


def test_dossier_versions_and_critical_banner(setup):
    sid, src, e, _ = setup
    _supported_claim(sid, e)
    ev_svc.classify_source(SourceClassificationInput(source_id=src, source_type="secondary",
                                                     access_status="inaccessible", note="Paywalled now"))
    first = dossier_service.save_dossier(sid, "First draft")
    second = dossier_service.save_dossier(sid)
    assert (first.version, second.version) == (1, 2)
    content = dossier_service.dossier_content(first.id)
    assert "version 1" in content and "critical issues outstanding" in content
    assert [d.version for d in dossier_service.session_dossiers(sid)] == [2, 1]
    with session_scope() as s:
        assert s.query(Dossier).count() == 2
