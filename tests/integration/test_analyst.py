"""The Analyst agent: claims from recorded evidence (pending review) and contradictions."""

from __future__ import annotations

import threading

import pytest

from agents.analyst import ANALYST, start_analyst
from agents.runtime import create_run, execute_run, get_run
from integrations.sources.openalex import normalize_work
from schemas.evidence import EvidenceInput
from schemas.research import ResearchInput
from services import evidence_service, proposal_service, research_service, source_service
from services.evidence_service import RuleViolation
from tests.fixtures.openalex import work
from tests.integration.test_agents import call, llm



@pytest.fixture
def ai(monkeypatch, migrated_db):
    from config import load_settings

    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    return load_settings()


FINISH = call("finish", {"summary": "Two accounts of the sailing month.", "open_questions": []})
AUGUST = "Ships probably left the port in late August, once the monsoon had eased."
SEPTEMBER = "The fleet sailed from Calicut in mid-September."


@pytest.fixture
def evidence(migrated_db):
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="When did ships leave Calicut?"))
    a = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    b = source_service.register_candidate(sid, normalize_work(work(2)), "q").source_id
    e1 = evidence_service.add_evidence(EvidenceInput(source_id=a, research_session_id=sid, excerpt=AUGUST,
                                                     locator_type="page", locator_value="214"))
    e2 = evidence_service.add_evidence(EvidenceInput(source_id=b, research_session_id=sid, excerpt=SEPTEMBER,
                                                     locator_type="page", locator_value="9"))
    return sid, e1, e2


def run(ai, sid, turns):
    service, client = llm(ai, turns)
    run_id = create_run(ANALYST, goal="g", research_session_id=sid)
    variables = {"title": "Ports", "question": "When?", "evidence_count": "2", "max_claims": "6",
                 "max_contradictions": "3"}
    return execute_run(ANALYST, run_id, llm=service, variables=variables, scratch={}), client


def claim(text, links, reason="Dates the departure."):
    return call("propose_claim", {"claim_text": text, "claim_type": "factual", "evidence": links, "reason": reason}, "pc")


def outputs(client):
    return [i["output"] for i in client.requests[-1]["input_items"] if i.get("type") == "function_call_output"]


def test_analyst_proposes_claim_and_contradiction_and_approval_never_verifies(ai, evidence):
    sid, e1, e2 = evidence
    result, client = run(ai, sid, [
        [call("list_evidence", {}, "le"), call("list_claims", {}, "lc")],
        [claim("Ships probably left the port in late August.",
               [{"evidence_id": e1, "relationship": "supports", "basis": "Ships probably left the port in late August, once the monsoon had eased"}]),
         call("flag_contradiction", {"evidence_a": e1, "basis_a": "late August", "evidence_b": e2,
                                     "basis_b": "mid-September", "explanation": "They give different months."}, "fc")],
        [FINISH],
    ])
    assert result.status == "completed"
    assert "late August" in outputs(client)[0], "list_evidence showed the excerpts"

    proposals = {p.kind: p for p in proposal_service.list_proposals(research_session_id=sid)}
    assert set(proposals) == {"claim", "contradiction"}
    assert evidence_service.session_claims(sid) == [], "nothing is a claim until a person approves"

    approved = proposal_service.approve(proposals["claim"].id)
    [c] = evidence_service.session_claims(sid)
    assert approved.result_ref == f"claim:{c.id}"
    assert (c.origin, c.verification_status) == ("ai_extracted", "pending_review"), "never verified by an agent"
    assert [(link.evidence.id, link.relationship) for link in c.links] == [(e1, "supports")]
    assert "Agent-proposed (analyst" in c.links[0].reviewer_notes

    conflict = proposal_service.approve(proposals["contradiction"].id)
    assert conflict.result_ref == "contradiction:acknowledged"
    assert [link.evidence.id for link in evidence_service.session_claims(sid)[0].links] == [e1], "nothing else changed"


def test_bases_must_be_verbatim_and_claims_need_support(ai, evidence):
    sid, e1, e2 = evidence
    result, client = run(ai, sid, [
        [call("list_evidence", {}, "le")],
        [claim("Ships certainly left in early August.",
               [{"evidence_id": e1, "relationship": "supports", "basis": "certainly left in early August"}])],
        [claim("Ships left in September.",
               [{"evidence_id": e2, "relationship": "contextualizes", "basis": SEPTEMBER}])],
        [FINISH],
    ])
    assert result.status == "completed"
    texts = [i["output"] for r in client.requests[2:] for i in r["input_items"][-1:]]
    assert any("copied exactly" in t for t in texts)
    assert any("must support the claim" in t for t in texts)
    assert proposal_service.list_proposals(research_session_id=sid) == []


def test_analyst_claim_basis_must_be_long_enough_but_contradiction_bases_may_be_short(ai, evidence):
    """CR-03: a one- or two-word basis can't carry an AI claim. Contradictions point at the
    conflicting details, so their (verbatim) bases may be short."""
    sid, e1, e2 = evidence
    run_id = create_run(ANALYST, goal="g", research_session_id=sid)
    with pytest.raises(RuleViolation, match="too short"):
        proposal_service.propose_claim(run_id, sid, "Ships probably left in late August.", "factual",
                                       [{"evidence_id": e1, "relationship": "supports", "basis": "late August"}], "x")
    assert proposal_service.propose_claim(run_id, sid, "Ships probably left in late August.", "factual",
                                          [{"evidence_id": e1, "relationship": "supports", "basis": AUGUST}], "x")
    assert proposal_service.propose_contradiction(run_id, sid, e1, "late August", e2, "mid-September", "Months differ.")


def test_analyst_must_list_before_citing_and_cannot_cite_other_sessions(ai, evidence):
    sid, e1, _ = evidence
    other = research_service.create_session(ResearchInput(title="Other", research_question="Unrelated question?"))
    result, client = run(ai, sid, [
        [claim("Ships left in late August.", [{"evidence_id": e1, "relationship": "supports", "basis": "late August"}])],
        [FINISH],
    ])
    assert "Call list_evidence first" in outputs(client)[0]
    with pytest.raises(RuleViolation, match="not recorded in this research"):
        proposal_service.propose_claim(create_run(ANALYST, goal="g", research_session_id=other), other,
                                       "Ships left in late August.", "factual",
                                       [{"evidence_id": e1, "relationship": "supports", "basis": "late August"}], "x")


def test_invalid_claim_is_reported_to_the_agent_not_a_crash(ai, evidence):
    sid, e1, _ = evidence
    result, client = run(ai, sid, [
        [call("list_evidence", {}, "le")],
        [claim("Short.", [{"evidence_id": e1, "relationship": "supports", "basis": "late August"}])],
        [FINISH],
    ])
    assert result.status == "completed"
    assert "Invalid claim" in outputs(client)[-1]


def test_contradiction_needs_two_distinct_items_and_is_deduplicated(ai, evidence):
    sid, e1, e2 = evidence
    run_id = create_run(ANALYST, goal="g", research_session_id=sid)
    with pytest.raises(RuleViolation, match="two different"):
        proposal_service.propose_contradiction(run_id, sid, e1, "late August", e1, "late August", "Same.")
    a = proposal_service.propose_contradiction(run_id, sid, e1, "late August", e2, "mid-September", "Months differ.")
    b = proposal_service.propose_contradiction(run_id, sid, e2, "mid-September", e1, "late August", "Again.")
    assert a.id == b.id


def test_analyst_needs_evidence_and_runs_in_the_background(ai, evidence):
    empty = research_service.create_session(ResearchInput(title="Empty", research_question="No evidence yet here?"))
    with pytest.raises(RuleViolation, match="no recorded evidence"):
        start_analyst(empty)
    sid, e1, _ = evidence
    service, _ = llm(ai, [[call("list_evidence", {}, "le")],
                          [claim("Ships probably left in late August.",
                                 [{"evidence_id": e1, "relationship": "supports", "basis": AUGUST}])],
                          [FINISH]])
    run_id = start_analyst(sid, llm=service)
    for t in [t for t in threading.enumerate() if t.name == f"agent-run-{run_id}"]:
        t.join(timeout=10)
    assert get_run(run_id).status == "completed"
    assert [p.kind for p in proposal_service.list_proposals(run_id=run_id)] == ["claim"]
