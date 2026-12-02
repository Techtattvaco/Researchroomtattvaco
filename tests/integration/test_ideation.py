"""The Ideation agent: distinct concepts from verified research, labels checked strictly."""

from __future__ import annotations

import threading

import pytest

from agents.ideation import IDEATION, start_ideation
from agents.runtime import create_run, execute_run, get_run
from schemas.research import ResearchInput
from services import idea_service, research_service
from services.evidence_service import RuleViolation
from tests.integration.test_agents import call, llm
from tests.integration.test_writer import ai, claims  # noqa: F401  (fixtures)

FINISH = call("finish", {"summary": "One concept about the sailing season.", "research_needed": []})
FIT = {"suitability": "medium", "rationale": "Works."}


def concept(elements, title="The Late August Fleet"):
    return {
        "title": title, "logline": "Merchants race the monsoon.", "synopsis": "A season on the Malabar coast.",
        "primary_format": "documentary",
        "format_suitability": {f: FIT for f in ("feature_film", "limited_series", "multi_season_series", "documentary",
                                                "docuseries", "anthology", "short_film")},
        "story_elements": elements,
        "scores": {"human_conflict": 10, "character_potential": 9, "emotional_resonance": 8, "visual_potential": 12,
                   "originality": 99, "cultural_historical_richness": 8, "narrative_structure": 7,
                   "contemporary_relevance": 3, "rationale": "Strong visuals."},
        "sensitivity_notes": [],
    }


def run(ai, sid, turns):
    service, client = llm(ai, turns)
    run_id = create_run(IDEATION, goal="g", research_session_id=sid)
    variables = {"question": "When?", "purpose": "Doc", "formats": "any", "max_concepts": "3"}
    return execute_run(IDEATION, run_id, llm=service, variables=variables, scratch={}), client


def outputs(client):
    return [i["output"] for i in client.requests[-1]["input_items"] if i.get("type") == "function_call_output"]


def test_ideation_adds_an_exploring_idea_with_clamped_score(ai, claims):
    sid, verified, _, pending = claims
    result, client = run(ai, sid, [
        [call("list_claims", {}, "lc"), call("list_ideas", {}, "li")],
        [call("propose_concept", concept([
            {"text": "Ships probably left Calicut in late August.", "label": "verified_fact", "claim_ids": [verified]},
            {"text": "A young pilot reads the clouds.", "label": "fictional_invention", "claim_ids": []},
        ]), "pc")],
        [FINISH],
    ])
    assert result.status == "completed"
    assert "forty ships" not in outputs(client)[0], "pending claims are not offered"
    [idea] = idea_service.session_ideas(sid)
    assert (idea.creative_status, idea.is_ai_generated, idea.prompt) == ("exploring", True, "ideation_agent v1")
    assert idea.scores["originality"] == 15 and idea.score == 72, "clamped to the maximum and totalled in code"
    assert any("originality" in w for w in idea.integrity_warnings)
    assert [e.effective_label for e in idea.elements] == ["verified_fact", "fictional_invention"]


def test_overreaching_labels_are_refused_not_downgraded(ai, claims):
    sid, verified, _, _ = claims
    result, client = run(ai, sid, [
        [call("list_claims", {}, "lc")],
        [call("propose_concept", concept([
            {"text": "Forty ships sailed together.", "label": "verified_fact", "claim_ids": []},
            {"text": "Merchants feared the storms.", "label": "supported_interpretation", "claim_ids": []},
            {"text": "Ships left in August.", "label": "verified_fact", "claim_ids": [9999]},
        ]), "pc")],
        [FINISH],
    ])
    refusal = outputs(client)[-1]
    assert "verified_fact but cites no supported claim" in refusal
    assert "supported_interpretation but cites no claim" in refusal
    assert "unknown claim id(s) [9999]" in refusal
    assert idea_service.session_ideas(sid) == []


def test_ideation_must_list_claims_first_and_needs_a_supported_claim(ai, claims):
    sid, verified, _, _ = claims
    result, client = run(ai, sid, [
        [call("propose_concept", concept([{"text": "x", "label": "fictional_invention", "claim_ids": []}]), "pc")],
        [FINISH],
    ])
    assert "Call list_claims first" in outputs(client)[0]
    empty = research_service.create_session(ResearchInput(title="Empty", research_question="Nothing verified yet?"))
    with pytest.raises(RuleViolation, match="Verify at least one claim"):
        start_ideation(empty)
    with pytest.raises(RuleViolation, match="Unknown format"):
        start_ideation(sid, formats=["opera"])


def test_ideation_runs_in_the_background(ai, claims):
    sid, verified, _, _ = claims
    service, _ = llm(ai, [[call("list_claims", {}, "lc")],
                          [call("propose_concept", concept([{"text": "Ships probably left in late August.",
                                                             "label": "verified_fact", "claim_ids": [verified]}]), "pc")],
                          [FINISH]])
    run_id = start_ideation(sid, formats=["documentary"], llm=service)
    for t in [t for t in threading.enumerate() if t.name == f"agent-run-{run_id}"]:
        t.join(timeout=10)
    assert get_run(run_id).status == "completed"
    assert len(idea_service.session_ideas(sid)) == 1
