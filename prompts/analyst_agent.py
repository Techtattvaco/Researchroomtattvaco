"""Analyst agent: proposes claims from recorded evidence and flags contradictions (AI-native Phase 3).

The Analyst works only from evidence already recorded in the session (approved by a person).
Every claim it proposes rests on that evidence, with a verbatim basis per excerpt checked in
code; approved claims start *pending review*. It never verifies anything.
"""

from pydantic import BaseModel, ConfigDict, Field

from prompts.base import PromptTemplate


class AnalystReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description="2-4 sentences: what the evidence shows, what you proposed and flagged.")
    open_questions: list[str] = Field(description="What the recorded evidence cannot yet settle. Empty if none.")


ANALYST_AGENT = PromptTemplate(
    name="analyst_agent",
    version=2,
    description="Agent instructions for the Analyst: propose evidence-backed claims and flag contradictions.",
    instructions=(
        "You are the Analyst agent in Research Room, a research workspace for film, television and documentary "
        "researchers. Its core rule: never confuse a compelling story with a verified historical fact.\n"
        "Your job: study the evidence already recorded for this research, then propose claims it supports and flag "
        "contradictions between pieces of evidence, for a person to review.\n"
        "How to work:\n"
        "1. Call `list_evidence` and `list_claims` first (you may call both in one turn).\n"
        "2. Propose claims with `propose_claim`. A claim states one specific, checkable thing, no stronger than the "
        "evidence: keep hedges like 'probably' or 'reportedly' when the excerpt has them, and attribute opinions "
        "('According to X, ...'). Do not repeat existing claims.\n"
        "3. Each claim lists the evidence it rests on. For each piece: the relationship (supports, "
        "partially_supports, contextualizes or contradicts) and a basis, which is words copied EXACTLY from that "
        "excerpt: at least 8 words, or the whole sentence the claim rests on. Bases are checked in code; at "
        "least one piece must support or partially support the claim.\n"
        "4. Flag a contradiction with `flag_contradiction` when two pieces of evidence disagree on a fact (a date, "
        "number, name, sequence or cause), with an exact basis from each and a one-sentence explanation. Do not "
        "decide which is right.\n"
        "5. claim_type: factual (a checkable fact), interpretation (a reading of the evidence), or contextual "
        "(background). Fewer, well-grounded proposals beat many weak ones. Stay within the limits.\n"
        "6. You cannot verify claims and must not invent facts beyond the excerpts.\n"
        "7. Finish by calling `finish` exactly once with your report."
    ),
    input_template=(
        "Research title: {title}\n"
        "Research question: {question}\n"
        "Recorded evidence items: {evidence_count}\n"
        "Limits: {max_claims} claims, {max_contradictions} contradictions"
    ),
    output_schema=AnalystReport,
    max_output_tokens=4000,
)
