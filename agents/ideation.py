"""The Ideation agent: develop creative concepts from verified research, one at a time.

Tools (each runs as the person who started the run):
- ``list_claims``     → the research's supported and disputed claims (ids and status).
- ``list_ideas``      → existing ideas, so concepts don't repeat.
- ``propose_concept`` → ``idea_service.create_agent_concept``: stored as an AI-generated idea in
  "exploring"; labels checked strictly, scores clamped and totalled in code.
"""

from __future__ import annotations

from agents.runtime import AgentDefinition, Limits, RunContext, Tool, create_run, execute_in_background
from core.access import requires
from core.enums import ClaimStatus
from prompts.creative_ideation import Concept
from prompts.ideation_agent import IDEATION_AGENT
from services import idea_service, research_service
from services.evidence_service import RuleViolation
from pydantic import BaseModel, ConfigDict

MAX_CONCEPTS = 3


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _list_claims(ctx: RunContext, args: NoArgs) -> dict:
    claims = idea_service.eligible_claims(ctx.research_session_id)
    ctx.scratch["listed"] = True
    return {"claims": [{"id": c.id, "status": c.status, "claim": c.text[:400]} for c in claims[:60]]}


def _list_ideas(ctx: RunContext, args: NoArgs) -> dict:
    ideas = idea_service.session_ideas(ctx.research_session_id)
    return {"ideas": [{"title": i.title, "format": i.format, "status": i.creative_status,
                       "logline": (i.logline or "")[:200]} for i in ideas[:30]]}


def _propose(ctx: RunContext, args: Concept) -> dict:
    if not ctx.scratch.get("listed"):
        raise RuleViolation("Call list_claims first.")
    made = ctx.scratch.setdefault("concepts", [])
    if len(made) >= MAX_CONCEPTS:
        raise RuleViolation("Concept limit reached. Call finish with your report.")
    idea_id = idea_service.create_agent_concept(ctx.research_session_id, args, run_id=ctx.run_id)
    made.append(idea_id)
    detail = idea_service.idea_detail(idea_id)
    return {"idea_id": idea_id, "score": detail.score, "warnings": detail.integrity_warnings}


IDEATION = AgentDefinition(
    name="ideation",
    template=IDEATION_AGENT,
    tools=(
        Tool("list_claims", "List the research's supported and disputed claims with ids.", NoArgs, _list_claims),
        Tool("list_ideas", "List existing ideas for this research.", NoArgs, _list_ideas),
        Tool("propose_concept", "Add one concept to the Idea Lab as 'exploring'. Labels are checked in code.",
             Concept, _propose),
    ),
    limits=Limits(max_steps=8, max_tokens=60_000, max_seconds=180),
)


@requires("research.write")
def start_ideation(research_session_id: int, *, formats: list[str] | None = None, limits: Limits | None = None,
                   llm=None) -> int:
    """Create the Ideation run and execute it in the background; returns the run id at once."""
    claims = idea_service.eligible_claims(research_session_id)
    if not any(c.status == ClaimStatus.SUPPORTED.value for c in claims):
        raise RuleViolation("Verify at least one claim as supported before developing creative directions.")
    bad = [f for f in formats or [] if f not in idea_service.FORMATS]
    if bad:
        raise RuleViolation(f"Unknown format(s): {', '.join(bad)}.")
    detail = research_service.get_session(research_session_id)
    run_id = create_run(IDEATION, goal=f"Develop creative concepts for: {detail.research_question}",
                        research_session_id=research_session_id, limits=limits)
    execute_in_background(IDEATION, run_id, llm=llm,
                          variables={"question": detail.research_question, "purpose": detail.purpose or "Not specified",
                                     "formats": ", ".join(formats) if formats else "any",
                                     "max_concepts": str(MAX_CONCEPTS)},
                          scratch={})
    return run_id
