"""Creative intelligence: concepts generated from verified research (spec §00 5.4, §02.3, §11.3).

Safeguards, all enforced in code rather than trusted to the model:
- Generation needs at least one *supported* claim; only supported and disputed
  claims are offered to the model, each with its id and status.
- Claim ids the model cites that were not offered are removed and flagged.
- Scores are clamped to the spec's per-dimension maxima (out-of-range values are
  flagged) and the total is computed here, never taken from the model.
- Labels are re-evaluated against *current* claim statuses whenever a concept is
  shown: an element appears as a verified fact only while it cites a supported claim.
- Concepts are AI-generated and start as "exploring"; people shortlist, park or reject.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select

from core.database import session_scope
from core.enums import ClaimStatus, CreativeStatus, ProductionFormat
from core.models import Claim, Idea, IdeaClaim, ResearchSession
from core.access import requires
from prompts import CREATIVE_IDEATION
from prompts.creative_ideation import OPPORTUNITY_WEIGHTS
from prompts.ideation_agent import IDEATION_AGENT
from repositories import audit_repository as audit
from services.evidence_service import RuleViolation
from services.llm_service import LLMService
from services.research_service import NotFoundError, get_session
from services import rate_limit_service

OFFERED_STATUSES = (ClaimStatus.SUPPORTED.value, ClaimStatus.DISPUTED.value)
FORMATS = [f.value for f in ProductionFormat if f != ProductionFormat.UNDECIDED]
DIMENSION_LABELS = {
    "human_conflict": "Human conflict", "character_potential": "Character potential",
    "emotional_resonance": "Emotional resonance", "visual_potential": "Visual potential",
    "originality": "Originality and discovery", "cultural_historical_richness": "Cultural and historical richness",
    "narrative_structure": "Narrative structure", "contemporary_relevance": "Contemporary relevance",
}
GROUNDED_LABELS = ("verified_fact", "supported_interpretation")


def score_band(score: int | None) -> str:
    """Spec §11.3 editorial interpretation."""
    if score is None:
        return "Not scored"
    if score >= 85:
        return "Strong development candidate"
    if score >= 70:
        return "Promising"
    if score >= 55:
        return "Further exploration required"
    return "Limited current story potential"


@dataclass(frozen=True)
class EligibleClaim:
    id: int
    text: str
    status: str


@dataclass(frozen=True)
class ElementView:
    text: str
    ai_label: str
    effective_label: str
    claims: tuple[EligibleClaim, ...]
    problem: str | None


@dataclass(frozen=True)
class IdeaDetail:
    id: int
    research_session_id: int | None
    session_title: str | None
    title: str
    logline: str | None
    synopsis: str | None
    format: str
    creative_status: str
    score: int | None
    band: str
    scores: dict[str, int]
    score_rationale: str | None
    format_suitability: list[dict]
    elements: tuple[ElementView, ...]
    sensitivity_notes: list[str]
    integrity_warnings: list[str]
    is_ai_generated: bool
    model: str | None
    prompt: str | None
    editorial_note: str | None
    created_at: datetime
    label_problems: int = field(default=0)


def eligible_claims(research_session_id: int) -> list[EligibleClaim]:
    with session_scope() as s:
        rows = s.scalars(select(Claim).where(Claim.research_session_id == research_session_id,
                                             Claim.verification_status.in_(OFFERED_STATUSES))
                         .order_by(Claim.id))
        return [EligibleClaim(c.id, c.claim_text, c.verification_status) for c in rows]


def _claims_block(claims: list[EligibleClaim]) -> str:
    return "\n".join(f"- id {c.id} ({c.status}): {c.text}" for c in claims)


def _clean_concept(concept, offered: dict[int, EligibleClaim]) -> tuple[dict, int, list[str]]:
    warnings: list[str] = []
    scores = {}
    raw = concept.scores.model_dump()
    for key, maximum in OPPORTUNITY_WEIGHTS.items():
        value = int(raw[key])
        if not 0 <= value <= maximum:
            warnings.append(f"Score for {DIMENSION_LABELS[key].lower()} was {value}; limited to 0–{maximum}.")
            value = max(0, min(maximum, value))
        scores[key] = value
    total = sum(scores.values())

    elements = []
    for el in concept.story_elements:
        kept = [cid for cid in dict.fromkeys(el.claim_ids) if cid in offered]
        unknown = [cid for cid in el.claim_ids if cid not in offered]
        if unknown:
            warnings.append(f"Removed reference to claim id(s) {', '.join(map(str, unknown))} — not part of "
                            f"this research's verified claims (element: “{el.text[:80]}”).")
        elements.append({"text": el.text, "label": el.label, "claim_ids": kept})

    fits = [{"format": fmt, **fit} for fmt, fit in concept.format_suitability.model_dump().items()]
    content = {"story_elements": elements, "scores": scores, "score_rationale": concept.scores.rationale,
               "format_suitability": fits, "sensitivity_notes": list(concept.sensitivity_notes)}
    return content, total, warnings


@requires("research.write")
def generate_concepts(research_session_id: int, *, formats: list[str] | None = None, count: int = 3,
                      llm: LLMService | None = None) -> list[int]:
    if not 1 <= count <= 4:
        raise RuleViolation("Generate between 1 and 4 concepts at a time.")
    claims = eligible_claims(research_session_id)
    if not any(c.status == ClaimStatus.SUPPORTED.value for c in claims):
        raise RuleViolation("Verify at least one claim as supported before developing creative directions.")
    detail = get_session(research_session_id)
    rate_limit_service.count(rate_limit_service.AI)  # P0 T12: per-person rate limit
    run = (llm or LLMService()).run(
        CREATIVE_IDEATION, operation="creative_ideation", research_session_id=research_session_id,
        question=detail.research_question, purpose=detail.purpose or "Not specified",
        formats=", ".join(formats) if formats else "any", count=str(count), claims=_claims_block(claims),
    )
    offered = {c.id: c for c in claims}
    created = []
    with session_scope() as s:
        rs = s.get(ResearchSession, research_session_id)
        for concept in run.output.concepts:
            content, total, warnings = _clean_concept(concept, offered)
            idea = Idea(project_id=rs.project_id, research_session_id=research_session_id,
                        title=concept.title[:300], logline=concept.logline, synopsis=concept.synopsis,
                        format=concept.primary_format, creative_status=CreativeStatus.EXPLORING.value,
                        score=total, content=content, integrity_warnings=warnings, is_ai_generated=True,
                        model=run.model, prompt_name=run.prompt_name, prompt_version=run.prompt_version,
                        ai_usage_log_id=run.usage_log_id)
            s.add(idea)
            s.flush()
            for cid in sorted({cid for el in content["story_elements"] for cid in el["claim_ids"]}):
                s.add(IdeaClaim(idea_id=idea.id, claim_id=cid, relationship_type="referenced"))
            audit.record(s, "idea.generated", "idea", idea.id,
                         {"research_session_id": research_session_id, "score": total,
                          "warnings": len(warnings), "ai_usage_log_id": run.usage_log_id})
            created.append(idea.id)
    return created


def check_labels(concept, offered: dict[int, EligibleClaim]) -> None:
    """Strict check for agent concepts (Ideation agent, Phase 5): refuse instead of downgrading.

    - verified_fact: must cite at least one claim that is supported (not disputed).
    - supported_interpretation: must cite at least one offered claim.
    - Any cited id must be one of the offered claims.
    """
    problems = []
    for i, el in enumerate(concept.story_elements, start=1):
        unknown = [c for c in el.claim_ids if c not in offered]
        if unknown:
            problems.append(f"element {i} cites unknown claim id(s) {unknown}")
        cited = [offered[c] for c in el.claim_ids if c in offered]
        if el.label == "verified_fact" and not any(c.status == ClaimStatus.SUPPORTED.value for c in cited):
            problems.append(f"element {i} is labelled verified_fact but cites no supported claim "
                            "(label it unverified_claim, creative_hypothesis or fictional_invention)")
        if el.label == "supported_interpretation" and not cited:
            problems.append(f"element {i} is labelled supported_interpretation but cites no claim")
    if not concept.story_elements:
        problems.append("a concept needs story elements")
    if problems:
        raise RuleViolation("Concept refused: " + "; ".join(problems) + ".")


@requires("research.write")
def create_agent_concept(research_session_id: int, concept, *, run_id: int) -> int:
    """Store one concept proposed by the Ideation agent as an AI-generated idea ("exploring").

    Labels are checked strictly first (``check_labels``); scores are clamped and the total
    computed here, exactly as for ``generate_concepts``.
    """
    claims = eligible_claims(research_session_id)
    offered = {c.id: c for c in claims}
    check_labels(concept, offered)
    content, total, warnings = _clean_concept(concept, offered)
    content["agent_run_id"] = run_id
    with session_scope() as s:
        rs = s.get(ResearchSession, research_session_id)
        if rs is None:
            raise NotFoundError(f"Research session {research_session_id} not found")
        idea = Idea(project_id=rs.project_id, research_session_id=research_session_id, title=concept.title[:300],
                    logline=concept.logline, synopsis=concept.synopsis, format=concept.primary_format,
                    creative_status=CreativeStatus.EXPLORING.value, score=total, content=content,
                    integrity_warnings=warnings, is_ai_generated=True, model=None,
                    prompt_name=IDEATION_AGENT.name, prompt_version=IDEATION_AGENT.version)
        s.add(idea)
        s.flush()
        for cid in sorted({cid for el in content["story_elements"] for cid in el["claim_ids"]}):
            s.add(IdeaClaim(idea_id=idea.id, claim_id=cid, relationship_type="referenced"))
        audit.record(s, "idea.generated", "idea", idea.id,
                     {"research_session_id": research_session_id, "score": total, "warnings": len(warnings),
                      "agent_run_id": run_id})
        return idea.id


def _evaluate(el: dict, statuses: dict[int, EligibleClaim]) -> ElementView:
    cited = tuple(statuses[cid] for cid in el.get("claim_ids", []) if cid in statuses)
    label = el.get("label", "creative_hypothesis")
    effective, problem = label, None
    if label in GROUNDED_LABELS:
        supported = [c for c in cited if c.status == ClaimStatus.SUPPORTED.value]
        if not supported:
            effective = "unverified_claim"
            if any(c.status == ClaimStatus.DISPUTED.value for c in cited):
                problem = "Relies on a disputed claim, so it cannot be presented as established."
            elif cited:
                problem = "The claim it cites is no longer supported."
            else:
                problem = "Labelled as grounded in research but cites no supported claim."
    return ElementView(el.get("text", ""), label, effective, cited, problem)


def _claim_statuses(claim_ids: set[int]) -> dict[int, EligibleClaim]:
    if not claim_ids:
        return {}
    with session_scope() as s:
        return {c.id: EligibleClaim(c.id, c.claim_text, c.verification_status)
                for c in s.scalars(select(Claim).where(Claim.id.in_(claim_ids)))}


def _detail(idea: Idea, session_title: str | None) -> IdeaDetail:
    content = idea.content or {}
    elements_raw = content.get("story_elements", [])
    statuses = _claim_statuses({cid for el in elements_raw for cid in el.get("claim_ids", [])})
    elements = tuple(_evaluate(el, statuses) for el in elements_raw)
    return IdeaDetail(
        idea.id, idea.research_session_id, session_title, idea.title, idea.logline, idea.synopsis,
        idea.format, idea.creative_status, idea.score, score_band(idea.score), content.get("scores", {}),
        content.get("score_rationale"), content.get("format_suitability", []), elements,
        content.get("sensitivity_notes", []), list(idea.integrity_warnings or []), idea.is_ai_generated,
        idea.model, f"{idea.prompt_name} v{idea.prompt_version}" if idea.prompt_name else None,
        idea.editorial_note, idea.created_at, sum(1 for e in elements if e.problem),
    )


def idea_detail(idea_id: int) -> IdeaDetail:
    with session_scope() as s:
        idea = s.get(Idea, idea_id)
        if idea is None:
            raise NotFoundError(f"Idea {idea_id} not found")
        rs = s.get(ResearchSession, idea.research_session_id) if idea.research_session_id else None
        return _detail(idea, rs.title if rs else None)


def session_ideas(research_session_id: int, statuses: list[str] | None = None) -> list[IdeaDetail]:
    with session_scope() as s:
        stmt = select(Idea).where(Idea.research_session_id == research_session_id)
        if statuses:
            stmt = stmt.where(Idea.creative_status.in_(statuses))
        rs = s.get(ResearchSession, research_session_id)
        return [_detail(i, rs.title if rs else None)
                for i in s.scalars(stmt.order_by(Idea.score.desc().nullslast(), Idea.id))]


@requires("editorial.decide")
def set_creative_status(idea_id: int, status: CreativeStatus, note: str | None = None) -> None:
    with session_scope() as s:
        idea = s.get(Idea, idea_id)
        if idea is None:
            raise NotFoundError(f"Idea {idea_id} not found")
        before = idea.creative_status
        idea.creative_status = status.value
        if note is not None:
            idea.editorial_note = note.strip() or None
        audit.record(s, "idea.status_changed", "idea", idea.id,
                     {"before": before, "after": status.value, "note": idea.editorial_note})
