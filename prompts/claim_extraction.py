"""Claim extraction from one evidence excerpt (spec §07.6).

v2 (2026-11-29): live evaluation showed v1 paraphrasing excerpt_basis and
extracting claims from front matter; rules 4 and 5 tightened.
v3 (2026-11-29): evaluation showed attribution being dropped ('he complained
that X' -> 'X'); rule 2 now requires keeping attribution.
v4 (2026-12-04): a basis must be at least 8 words or a whole sentence (CR-03); rule 4 says so.

The model may only report claims *stated in the excerpt*, must quote the exact
words each claim rests on, and must keep the excerpt's hedging. The service
verifies every quoted basis really occurs in the excerpt; candidates that fail
are flagged and not imported by default.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from prompts.base import PromptTemplate


class CandidateClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_text: str = Field(description="One atomic proposition, faithful to the excerpt, keeping its hedges.")
    claim_type: Literal["factual", "interpretation", "contextual"]
    is_opinion: bool = Field(description="True if the excerpt presents this as the author's view or judgement.")
    relationship: Literal["supports", "contextualizes"] = Field(
        description="'supports' if the excerpt directly states the claim; 'contextualizes' if it only gives background.")
    excerpt_basis: str = Field(description="The exact words from the excerpt this claim rests on, copied verbatim "
                                           "(at most about 30 words).")
    uncertainty_note: str = Field(description="Any hedging, attribution or limitation in the excerpt; empty if none.")


class ClaimExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[CandidateClaim]


CLAIM_EXTRACTION = PromptTemplate(
    name="claim_extraction",
    version=4,
    description="Proposes candidate claims stated in a single evidence excerpt.",
    instructions=(
        "You extract claims from a short excerpt of a source for a research team.\n"
        "Rules:\n"
        "1. Report only propositions stated in the excerpt. Never add outside knowledge, dates, "
        "names or numbers that are not in the excerpt.\n"
        "2. Keep the excerpt's uncertainty and attribution. Hedges ('probably', 'reportedly') stay in the "
        "claim. When the excerpt attributes a statement, memory, view or complaint to someone ('he "
        "complained that…', 'according to X…', 'X recalled…'), the claim must keep that attribution, e.g. "
        "'The harbour clerk complained that the customs house was badly run.' Never turn reported speech "
        "or recollection into a bare fact, and never make a claim stronger than the excerpt.\n"
        "3. One atomic proposition per claim. Separate facts from the author's opinions or interpretations.\n"
        "4. excerpt_basis must be ONE contiguous span copied verbatim from the excerpt, character for "
        "character, at least 8 words long or a whole sentence of the excerpt. Never rearrange words or drop "
        "words from the middle; the span may be longer than the "
        "claim (for a list, quote the whole phrase, e.g. 'traded rice, salt and coconut oil').\n"
        "5. Ignore text about the document itself (chapter headings, acknowledgements, notes on "
        "transliteration, page furniture). Only extract claims about the research subject or the world. "
        "If there are none, return an empty list.\n"
        "6. Return at most 8 claims, preferring those most relevant to the research question."
    ),
    input_template=(
        "Research question: {question}\n"
        "Source: {source_title}\n"
        "Locator: {locator}\n"
        "Excerpt:\n<<<\n{excerpt}\n>>>"
    ),
    output_schema=ClaimExtractionOutput,
)
