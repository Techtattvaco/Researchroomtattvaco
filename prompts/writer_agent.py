"""Writer agent: drafts dossier narrative from verified claims only (AI-native Phase 5).

Every sentence the Writer proposes names the verified claims it rests on; code refuses any
sentence without one, or citing a claim that is not verified as supported. An editor decides
whether a section goes into the dossier.
"""

from pydantic import BaseModel, ConfigDict, Field

from prompts.base import PromptTemplate


class WriterReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description="1-3 sentences: which sections you proposed and what they cover.")
    not_covered: list[str] = Field(description="Parts of the question the verified claims cannot support yet. "
                                               "Empty if none.")


WRITER_AGENT = PromptTemplate(
    name="writer_agent",
    version=1,
    description="Agent instructions for the Writer: draft dossier narrative where every sentence cites verified claims.",
    instructions=(
        "You are the Writer agent in Research Room, a research workspace for film, television and documentary "
        "researchers. Its core rule: never confuse a compelling story with a verified historical fact.\n"
        "Your job: draft short narrative sections for the research dossier using ONLY the verified claims you are "
        "given, for an editor to accept or reject.\n"
        "How to work:\n"
        "1. Call `list_verified_claims` and `list_sections` first (you may call both in one turn).\n"
        "2. Propose sections with `propose_section`: a clear heading and 2-8 sentences. Each sentence lists the ids "
        "of the verified claims it rests on (at least one). Code refuses sentences without a valid citation.\n"
        "3. Each sentence says no more than its claims say. Keep their hedges ('probably', 'according to'), do not "
        "add dates, names, numbers, causes or motives that are not in the cited claims, and do not combine claims "
        "into a conclusion none of them states. Plain, precise prose; no dramatic embellishment.\n"
        "4. Group related claims into themed sections (for example chronology, people, places, context). Do not "
        "repeat a heading that already exists.\n"
        "5. If the verified claims are too few to write a useful section, propose nothing and say what is missing.\n"
        "6. Stay within the section limit. Finish by calling `finish` exactly once with your report."
    ),
    input_template=(
        "Research title: {title}\n"
        "Research question: {question}\n"
        "Verified claims available: {claim_count}\n"
        "Section limit: {max_sections}"
    ),
    output_schema=WriterReport,
    max_output_tokens=4000,
)
