"""Creative intelligence guards with a deliberately misbehaving fake model."""

import pytest

from config import load_settings
from core.database import session_scope
from core.enums import CreativeStatus
from core.models import AuditLog, Claim, IdeaClaim
from integrations.llm import LLMResult, LLMUsage
from prompts.creative_ideation import Concept, FormatFit, FormatSuitability, IdeationOutput, OpportunityScores, StoryElement
from schemas.research import ResearchInput
from services import dossier_service, idea_service, research_service
from services.evidence_service import RuleViolation
from services.llm_service import LLMService

FIT = FormatFit(suitability="medium", rationale="Fits.")
ALL_FITS = FormatSuitability(**{f: FIT for f in idea_service.FORMATS})


def scores(**over):
    base = dict(human_conflict=12, character_potential=12, emotional_resonance=12, visual_potential=12,
                originality=12, cultural_historical_richness=8, narrative_structure=8, contemporary_relevance=4,
                rationale="Strong conflict.")
    base.update(over)
    return OpportunityScores(**base)


def concept(title, elements, **score_over):
    return Concept(title=title, logline="A clerk races the winds.", synopsis="Synopsis.", primary_format="limited_series",
                   format_suitability=ALL_FITS, story_elements=elements, scores=scores(**score_over),
                   sensitivity_notes=["Consult descendants."])


class Fake:
    provider = "fake"

    def __init__(self, output):
        self.output, self.calls = output, []

    def generate_structured(self, **kw):
        self.calls.append(kw)
        return LLMResult(self.output, "fake-model", "r", LLMUsage(10, 20, 30), 5)


@pytest.fixture
def ctx(monkeypatch, migrated_db):
    monkeypatch.setenv("OPENAI_MODEL", "fake-model")
    settings = load_settings()
    sid = research_service.create_session(ResearchInput(title="Harbour", research_question="How did winds shape the town?"))
    with session_scope() as s:
        rows = [Claim(research_session_id=sid, claim_text="Ships left in late August.", verification_status="supported"),
                Claim(research_session_id=sid, claim_text="A guild controlled pepper.", verification_status="disputed"),
                Claim(research_session_id=sid, claim_text="The clerk drank.", verification_status="unsupported")]
        s.add_all(rows)
        s.flush()
        ids = [r.id for r in rows]
    return sid, ids, (lambda out: LLMService(Fake(out), settings))


def test_requires_a_supported_claim(migrated_db, monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "m")
    sid = research_service.create_session(ResearchInput(title="Empty", research_question="Nothing verified yet?"))
    with pytest.raises(RuleViolation, match="supported"):
        idea_service.generate_concepts(sid, llm=LLMService(Fake(None), load_settings()))


def test_only_supported_and_disputed_claims_are_offered(ctx):
    sid, (sup, dis, uns), llm = ctx
    fake = Fake(IdeationOutput(concepts=[concept("A", [StoryElement(text="x", label="fictional_invention", claim_ids=[])])]))
    idea_service.generate_concepts(sid, llm=LLMService(fake, load_settings()))
    sent = fake.calls[0]["input_text"]
    assert f"id {sup} (supported)" in sent and f"id {dis} (disputed)" in sent
    assert "The clerk drank." not in sent
    assert fake.calls[0]["max_output_tokens"] == 12000


def test_guards_unknown_ids_scores_and_labels(ctx):
    sid, (sup, dis, uns), llm = ctx
    out = IdeationOutput(concepts=[concept("The Last Breeze", [
        StoryElement(text="Ships left in late August.", label="verified_fact", claim_ids=[sup]),
        StoryElement(text="The guild ruled the port.", label="verified_fact", claim_ids=[dis]),
        StoryElement(text="Mara finds a ledger.", label="fictional_invention", claim_ids=[]),
        StoryElement(text="The clerk was a drunk.", label="verified_fact", claim_ids=[uns, 99999]),
    ], narrative_structure=13)])
    [idea_id] = idea_service.generate_concepts(sid, count=1, llm=llm(out))
    idea = idea_service.idea_detail(idea_id)

    assert idea.score == 12 * 5 + 8 + 10 + 4, "total computed in code with the clamped value"
    assert any("narrative structure was 13" in w for w in idea.integrity_warnings)
    assert any("99999" in w for w in idea.integrity_warnings) and any(f"{uns}" in w for w in idea.integrity_warnings)
    labels = [(e.text, e.ai_label, e.effective_label) for e in idea.elements]
    assert labels[0][2] == "verified_fact"
    assert labels[1][2] == "unverified_claim" and "disputed" in idea.elements[1].problem
    assert labels[2][2] == "fictional_invention"
    assert labels[3][2] == "unverified_claim" and idea.elements[3].claims == ()
    assert idea.label_problems == 2
    assert len(idea.format_suitability) == 7
    assert idea.is_ai_generated and idea.prompt == "creative_ideation v5" and idea.creative_status == "exploring"
    assert idea.band == "Promising"
    with session_scope() as s:
        assert {r.claim_id for r in s.query(IdeaClaim).filter_by(idea_id=idea_id)} == {sup, dis}


def test_labels_are_rechecked_when_claims_change(ctx):
    sid, (sup, dis, uns), llm = ctx
    out = IdeationOutput(concepts=[concept("A", [StoryElement(text="Ships left in late August.",
                                                              label="verified_fact", claim_ids=[sup])])])
    [idea_id] = idea_service.generate_concepts(sid, count=1, llm=llm(out))
    assert idea_service.idea_detail(idea_id).elements[0].effective_label == "verified_fact"
    with session_scope() as s:
        s.get(Claim, sup).verification_status = "withdrawn"
    element = idea_service.idea_detail(idea_id).elements[0]
    assert element.effective_label == "unverified_claim" and "no longer supported" in element.problem


def test_count_limits(ctx):
    sid, _, llm = ctx
    with pytest.raises(RuleViolation):
        idea_service.generate_concepts(sid, count=5, llm=llm(None))


def test_status_and_dossier_creative_section(ctx):
    sid, (sup, dis, uns), llm = ctx
    out = IdeationOutput(concepts=[
        concept("Shortlisted One", [StoryElement(text="Ships left in late August.", label="verified_fact", claim_ids=[sup]),
                                    StoryElement(text="Mara is invented.", label="fictional_invention", claim_ids=[])]),
        concept("Parked Two", [StoryElement(text="x", label="creative_hypothesis", claim_ids=[])]),
    ])
    first, second = idea_service.generate_concepts(sid, count=2, llm=llm(out))
    idea_service.set_creative_status(first, CreativeStatus.SHORTLISTED, "Pitch this one")
    idea_service.set_creative_status(second, CreativeStatus.PARKED)
    md = dossier_service.build_markdown(sid)
    creative = md.split("## Creative directions")[1].split("## Limitations")[0]
    assert "Creative content — not historical record" in creative
    assert "Shortlisted One" in creative and "Parked Two" not in creative
    grounded = creative.split("**Grounded in verified research**")[1].split("**Fictional invention**")[0]
    assert "Ships left in late August." in grounded and f"claims {sup}" in grounded
    assert "Mara is invented." in creative.split("**Fictional invention**")[1]
    assert "Pitch this one" in creative
    with session_scope() as s:
        assert s.query(AuditLog).filter_by(action="idea.status_changed").count() == 2


def test_score_bands():
    assert [idea_service.score_band(x) for x in (90, 85, 84, 70, 69, 55, 54, None)] == [
        "Strong development candidate", "Strong development candidate", "Promising", "Promising",
        "Further exploration required", "Further exploration required", "Limited current story potential",
        "Not scored"]
