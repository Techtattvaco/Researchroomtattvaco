"""The Analyst agent: propose claims from recorded evidence and flag contradictions.

Tools (each runs as the person who started the run):
- ``list_evidence``      → the session's recorded evidence (people approved or entered it).
- ``list_claims``        → existing claims, so the Analyst doesn't repeat them.
- ``propose_claim``      → ``proposal_service.propose_claim`` (stored as unreviewed).
- ``flag_contradiction`` → ``proposal_service.propose_contradiction`` (stored as unreviewed).

Enforced in code: the Analyst can only cite evidence it listed in this run, every basis must
be verbatim from the cited excerpt, and claim/contradiction limits.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agents.runtime import AgentDefinition, Limits, RunContext, Tool, create_run, execute_in_background
from core.access import requires
from prompts.analyst_agent import ANALYST_AGENT
from services import evidence_service, proposal_service, research_service
from services.citation_service import locator_text
from services.evidence_service import RuleViolation

MAX_CLAIMS = 6
MAX_CONTRADICTIONS = 3
MAX_EVIDENCE_LISTED = 40
EXCERPT_CHARS = 600


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_id: int = Field(description="An evidence `id` from list_evidence.")
    relationship: Literal["supports", "partially_supports", "contextualizes", "contradicts"]
    basis: str = Field(description="Words copied exactly from that evidence's excerpt: at least 8 words, or a whole sentence.")


class ClaimArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_text: str = Field(description="One specific claim, 10-300 characters, no stronger than the evidence.")
    claim_type: Literal["factual", "interpretation", "contextual"]
    evidence: list[EvidenceLink] = Field(description="The evidence this claim rests on (at least one supporting).")
    reason: str = Field(description="One sentence: why this claim matters for the research question.")


class ContradictionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_a: int = Field(description="First evidence `id`.")
    basis_a: str = Field(description="Words copied exactly from the first excerpt.")
    evidence_b: int = Field(description="Second evidence `id`.")
    basis_b: str = Field(description="Words copied exactly from the second excerpt.")
    explanation: str = Field(description="One sentence: what they disagree about. Do not decide who is right.")


def _list_evidence(ctx: RunContext, args: NoArgs) -> dict:
    items = evidence_service.session_evidence(ctx.research_session_id)[:MAX_EVIDENCE_LISTED]
    ctx.scratch["listed"] = {e.id for e in items}
    out = []
    for e in items:
        item = {"id": e.id, "source": e.source_title[:150], "where": locator_text(e.locator_type, e.locator_value),
                "excerpt": e.excerpt[:EXCERPT_CHARS]}
        if e.source_retracted:
            item["source_retracted"] = True
        out.append({k: v for k, v in item.items() if v})
    if not out:
        return {"evidence": [], "hint": "No evidence is recorded yet. Call finish and say so."}
    return {"evidence": out}


def _list_claims(ctx: RunContext, args: NoArgs) -> dict:
    claims = evidence_service.session_claims(ctx.research_session_id)[:60]
    return {"claims": [{"id": c.id, "text": c.claim_text[:300], "status": c.verification_status,
                        "evidence_ids": sorted({link.evidence.id for link in c.links})} for c in claims]}


def _require_listed(ctx: RunContext, *ids: int) -> None:
    listed = ctx.scratch.get("listed")
    if listed is None:
        raise RuleViolation("Call list_evidence first.")
    unknown = [i for i in ids if i not in listed]
    if unknown:
        raise RuleViolation(f"Unknown evidence id(s) {unknown}. Only cite ids returned by list_evidence.")


def _propose_claim(ctx: RunContext, args: ClaimArgs) -> dict:
    _require_listed(ctx, *(link.evidence_id for link in args.evidence))
    made = ctx.scratch.setdefault("claims", set())
    key = " ".join(args.claim_text.lower().split())
    if key not in made and len(made) >= MAX_CLAIMS:
        raise RuleViolation("Claim limit reached. Call finish with your report.")
    p = proposal_service.propose_claim(ctx.run_id, ctx.research_session_id, args.claim_text, args.claim_type,
                                       [link.model_dump() for link in args.evidence], args.reason)
    made.add(key)
    return {"proposal_id": p.id, "status": p.status}


def _flag(ctx: RunContext, args: ContradictionArgs) -> dict:
    _require_listed(ctx, args.evidence_a, args.evidence_b)
    flagged = ctx.scratch.setdefault("contradictions", set())
    pair = tuple(sorted((args.evidence_a, args.evidence_b)))
    if pair not in flagged and len(flagged) >= MAX_CONTRADICTIONS:
        raise RuleViolation("Contradiction limit reached. Call finish with your report.")
    p = proposal_service.propose_contradiction(ctx.run_id, ctx.research_session_id, args.evidence_a, args.basis_a,
                                               args.evidence_b, args.basis_b, args.explanation)
    flagged.add(pair)
    return {"proposal_id": p.id, "status": p.status}


ANALYST = AgentDefinition(
    name="analyst",
    template=ANALYST_AGENT,
    tools=(
        Tool("list_evidence", "List the evidence recorded for this research (ids, sources, locators, excerpts).",
             NoArgs, _list_evidence),
        Tool("list_claims", "List existing claims and the evidence they cite.", NoArgs, _list_claims),
        Tool("propose_claim", "Propose a claim resting on recorded evidence, for a person to review. Never verifies.",
             ClaimArgs, _propose_claim),
        Tool("flag_contradiction", "Flag two pieces of recorded evidence that disagree, for a person to review.",
             ContradictionArgs, _flag),
    ),
    limits=Limits(max_steps=10, max_tokens=60_000, max_seconds=150),
)


@requires("research.write")
def start_analyst(research_session_id: int, *, limits: Limits | None = None, llm=None) -> int:
    """Create the Analyst's run and execute it in the background; returns the run id at once."""
    detail = research_service.get_session(research_session_id)
    count = len(evidence_service.session_evidence(research_session_id))
    if count == 0:
        raise RuleViolation("There is no recorded evidence in this research yet. Approve some of the Reader's "
                            "quotes, or record evidence by hand, first.")
    run_id = create_run(ANALYST, goal=f"Propose claims and flag contradictions for: {detail.research_question}",
                        research_session_id=research_session_id, limits=limits)
    execute_in_background(ANALYST, run_id, llm=llm,
                          variables={"title": detail.title, "question": detail.research_question,
                                     "evidence_count": str(count), "max_claims": str(MAX_CLAIMS),
                                     "max_contradictions": str(MAX_CONTRADICTIONS)},
                          scratch={})
    return run_id
