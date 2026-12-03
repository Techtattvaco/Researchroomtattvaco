"""The Writer agent: dossier narrative from verified claims only; editors accept it."""

from __future__ import annotations

import threading

import pytest

from agents.runtime import create_run, execute_run, get_run
from agents.writer import WRITER, start_writer
from core.access import Actor, PermissionDeniedError, acting_as
from integrations.sources.openalex import normalize_work
from schemas.evidence import ClaimInput, EvidenceInput, LinkInput, VerificationInput
from schemas.research import ResearchInput
from services import dossier_service, evidence_service, proposal_service, research_service, source_service
from services.evidence_service import RuleViolation
from tests.fixtures.openalex import work
from tests.integration.test_agents import call, llm

FINISH = call("finish", {"summary": "One section on the sailing season.", "not_covered": []})


@pytest.fixture
def ai(monkeypatch, migrated_db):
    from config import load_settings

    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    return load_settings()


def _claim(sid, src, text, excerpt, verify=True):
    ev = evidence_service.add_evidence(EvidenceInput(source_id=src, research_session_id=sid, excerpt=excerpt,
                                                     locator_type="page", locator_value="12"))
    cid = evidence_service.create_claim(ClaimInput(research_session_id=sid, claim_text=text))
    evidence_service.link_evidence(LinkInput(claim_id=cid, evidence_id=ev, relationship="supports"))
    if verify:
        evidence_service.set_verification(VerificationInput(claim_id=cid, status="supported", confidence="unassessed"))
    return cid


@pytest.fixture
def claims(migrated_db):
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="When did ships leave Calicut?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    verified = _claim(sid, src, "Ships probably left Calicut in late August.", "Ships probably left in late August.")
    second = _claim(sid, src, "The customs house recorded pepper and rice.", "The customs house recorded pepper and rice.")
    pending = _claim(sid, src, "The fleet carried forty ships.", "forty ships", verify=False)
    return sid, verified, second, pending


def run(ai, sid, turns):
    service, client = llm(ai, turns)
    run_id = create_run(WRITER, goal="g", research_session_id=sid)
    variables = {"title": "Ports", "question": "When?", "claim_count": "2", "max_sections": "4"}
    return execute_run(WRITER, run_id, llm=service, variables=variables, scratch={}), client


def section(heading, sentences):
    return call("propose_section", {"heading": heading, "sentences": sentences, "reason": "Covers the season."}, "ps")


def outputs(client):
    return [i["output"] for i in client.requests[-1]["input_items"] if i.get("type") == "function_call_output"]


def test_writer_drafts_a_section_editor_accepts_it_into_the_dossier(ai, claims):
    sid, verified, second, pending = claims
    result, client = run(ai, sid, [
        [call("list_verified_claims", {}, "lv"), call("list_sections", {}, "ls")],
        [section("The sailing season", [
            {"text": "Ships probably left Calicut in late August.", "claim_ids": [verified]},
            {"text": "The customs house recorded pepper and rice.", "claim_ids": [second]}])],
        [FINISH],
    ])
    assert result.status == "completed"
    listed = outputs(client)[0]
    assert "late August" in listed and "forty ships" not in listed, "only verified claims are offered"

    [p] = proposal_service.list_proposals(research_session_id=sid)
    assert (p.kind, p.title, p.status) == ("dossier_section", "The sailing season", "unreviewed")
    assert "## Narrative" not in dossier_service.build_markdown(sid), "nothing enters the dossier unreviewed"

    proposal_service.approve(p.id)
    md = dossier_service.build_markdown(sid)
    assert "## Narrative" in md and "### The sailing season" in md
    assert f"Ships probably left Calicut in late August. _(claims {verified})_" in md
    assert "AI-drafted narrative, accepted by an editor" in md


def test_every_sentence_must_cite_verified_claims(ai, claims):
    sid, verified, _, pending = claims
    result, client = run(ai, sid, [
        [call("list_verified_claims", {}, "lv")],
        [section("Fleet", [{"text": "The fleet carried forty ships.", "claim_ids": [pending]}])],
        [section("Season", [{"text": "Ships left in late August for Aden.", "claim_ids": []}])],
        [FINISH],
    ])
    assert result.status == "completed"
    texts = [r["input_items"][-1]["output"] for r in client.requests[2:]]
    assert any("not in list_verified_claims" in t for t in texts), "a pending claim can't be cited"
    assert any("cites no claim" in t for t in texts)
    assert proposal_service.list_proposals(research_session_id=sid) == []


def test_only_editors_accept_and_lapsed_claims_are_flagged(ai, claims):
    sid, verified, second, _ = claims
    run_id = create_run(WRITER, goal="g", research_session_id=sid)
    p = proposal_service.propose_dossier_section(
        run_id, sid, "Season", [{"text": "Ships probably left Calicut in late August.", "claim_ids": [verified]}], "x")

    from core.database import session_scope
    from core.models import User

    with session_scope() as s:
        s.add(User(email="r@example.test", display_name="R", role="researcher"))
    with session_scope() as s:
        uid = s.query(User).filter_by(email="r@example.test").one().id
    with acting_as(Actor(uid, "r@example.test", "R", "researcher")):
        with pytest.raises(PermissionDeniedError):
            proposal_service.approve(p.id)

    proposal_service.approve(p.id)  # the local owner is an editor
    evidence_service.set_verification(VerificationInput(claim_id=verified, status="unsupported", confidence="unassessed"))
    md = dossier_service.build_markdown(sid)
    assert f"[check: claim {verified} is no longer verified]" in md


def test_approval_rechecks_claims(ai, claims):
    sid, verified, _, _ = claims
    p = proposal_service.propose_dossier_section(
        create_run(WRITER, goal="g", research_session_id=sid), sid, "Season",
        [{"text": "Ships probably left Calicut in late August.", "claim_ids": [verified]}], "x")
    evidence_service.set_verification(VerificationInput(claim_id=verified, status="unsupported", confidence="unassessed"))
    with pytest.raises(RuleViolation, match="not verified as supported"):
        proposal_service.approve(p.id)


def test_writer_needs_verified_claims_and_runs_in_the_background(ai, claims):
    empty = research_service.create_session(ResearchInput(title="Empty", research_question="Nothing verified here?"))
    with pytest.raises(RuleViolation, match="No claims are verified"):
        start_writer(empty)
    sid, verified, _, _ = claims
    service, _ = llm(ai, [[call("list_verified_claims", {}, "lv")],
                          [section("Season", [{"text": "Ships probably left Calicut in late August.",
                                               "claim_ids": [verified]}])],
                          [FINISH]])
    run_id = start_writer(sid, llm=service)
    for t in [t for t in threading.enumerate() if t.name == f"agent-run-{run_id}"]:
        t.join(timeout=10)
    assert get_run(run_id).status == "completed"
    assert [p.kind for p in proposal_service.list_proposals(run_id=run_id)] == ["dossier_section"]
