"""The Writer agent: draft dossier narrative from verified claims, for an editor to accept.

Tools (each runs as the person who started the run):
- ``list_verified_claims`` → the session's claims verified as *supported*, with their evidence.
- ``list_sections``        → narrative sections already accepted or waiting for review.
- ``propose_section``      → ``proposal_service.propose_dossier_section`` (stored as unreviewed).

Enforced in code: every sentence cites at least one claim the Writer listed in this run that is
verified as supported; section and length limits. Accepting a section needs ``editorial.decide``.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from agents.runtime import AgentDefinition, Limits, RunContext, Tool, create_run, execute_in_background
from core.access import requires
from core.enums import AgentProposalKind, AgentProposalStatus
from prompts.writer_agent import WRITER_AGENT
from services import evidence_service, proposal_service, research_service
from services.citation_service import locator_text
from services.evidence_service import RuleViolation

MAX_SECTIONS = 4
MAX_CLAIMS_LISTED = 60
EXCERPT_CHARS = 220


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Sentence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="One sentence, no stronger than its claims.")
    claim_ids: list[int] = Field(description="Ids of the verified claims this sentence rests on (at least one).")


class SectionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    heading: str = Field(description="Short section heading, 3-120 characters.")
    sentences: list[Sentence] = Field(description="2-8 sentences, each citing verified claims.")
    reason: str = Field(description="One sentence: what this section adds to the dossier.")


def _list_claims(ctx: RunContext, args: NoArgs) -> dict:
    claims = evidence_service.session_claims(ctx.research_session_id, ["supported"])[:MAX_CLAIMS_LISTED]
    ctx.scratch["listed"] = sorted(c.id for c in claims)  # JSON-friendly (runs may be resumed by a worker)
    if not claims:
        return {"claims": [], "hint": "No claims are verified yet. Call finish and say so."}
    out = []
    for c in claims:
        evidence = [{"source": link.evidence.source_title[:120],
                     "where": locator_text(link.evidence.locator_type, link.evidence.locator_value),
                     "excerpt": link.evidence.excerpt[:EXCERPT_CHARS]}
                    for link in c.links_of("supports", "partially_supports")][:2]
        out.append({"id": c.id, "claim": c.claim_text, "type": c.claim_type, "confidence": c.confidence_level,
                    "evidence": evidence})
    return {"claims": out}


def _list_sections(ctx: RunContext, args: NoArgs) -> dict:
    proposals = proposal_service.list_proposals(research_session_id=ctx.research_session_id)
    return {"sections": [{"heading": p.title, "status": p.status} for p in proposals
                         if p.kind == AgentProposalKind.DOSSIER_SECTION.value
                         and p.status != AgentProposalStatus.REJECTED.value]}


def _propose(ctx: RunContext, args: SectionArgs) -> dict:
    listed = set(ctx.scratch.get("listed") or [])
    if not listed:
        raise RuleViolation("Call list_verified_claims first.")
    cited = {c for s in args.sentences for c in s.claim_ids}
    unknown = sorted(cited - listed)
    if unknown:
        raise RuleViolation(f"Claim id(s) {unknown} were not in list_verified_claims. Cite only listed claims.")
    made = ctx.scratch.setdefault("sections", [])
    if len(made) >= MAX_SECTIONS:
        raise RuleViolation("Section limit reached. Call finish with your report.")
    p = proposal_service.propose_dossier_section(ctx.run_id, ctx.research_session_id, args.heading,
                                                 [s.model_dump() for s in args.sentences], args.reason)
    made.append(p.id)
    return {"proposal_id": p.id, "status": p.status, "heading": p.title}


WRITER = AgentDefinition(
    name="writer",
    template=WRITER_AGENT,
    tools=(
        Tool("list_verified_claims", "List the claims verified as supported, with their key evidence.", NoArgs,
             _list_claims),
        Tool("list_sections", "List narrative sections already accepted or waiting for review.", NoArgs,
             _list_sections),
        Tool("propose_section", "Propose a dossier section for an editor; every sentence cites verified claims.",
             SectionArgs, _propose),
    ),
    limits=Limits(max_steps=8, max_tokens=50_000, max_seconds=150),
)


@requires("research.write")
def start_writer(research_session_id: int, *, limits: Limits | None = None, llm=None) -> int:
    """Create the Writer's run and execute it in the background; returns the run id at once."""
    detail = research_service.get_session(research_session_id)
    count = len(proposal_service.supported_claims(research_session_id))
    if count == 0:
        raise RuleViolation("No claims are verified as supported yet. The Writer only writes from verified claims.")
    run_id = create_run(WRITER, goal=f"Draft dossier narrative for: {detail.research_question}",
                        research_session_id=research_session_id, limits=limits)
    execute_in_background(WRITER, run_id, llm=llm,
                          variables={"title": detail.title, "question": detail.research_question,
                                     "claim_count": str(count), "max_sections": str(MAX_SECTIONS)},
                          scratch={})
    return run_id
