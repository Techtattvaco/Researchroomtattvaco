"""Discovery agent (AI-native Phase 4): runs nightly and fills the Discovery Feed for editors.

It proposes two kinds of candidate, both stored unreviewed:
- **New sources**: recently published catalogue works relevant to an active research session.
- **Subject ideas**: new documentary or film subjects, each backed by at least two works its own
  searches returned in this run.
Grounding is enforced in code: only works seen in this run can be proposed or cited.
"""

from pydantic import BaseModel, ConfigDict, Field

from prompts.base import PromptTemplate


class DiscoveryReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description="2-4 sentences: what was searched and what was proposed.")
    queries_tried: list[str] = Field(description="Every search query used, in order.")
    gaps: list[str] = Field(description="Themes where nothing new or relevant was found. Empty if none.")


DISCOVERY_AGENT = PromptTemplate(
    name="discovery_agent",
    version=1,
    description="Nightly Discovery agent: propose newly published sources for active research, and subject ideas.",
    instructions=(
        "You are the Discovery agent in Research Room, a research workspace for film, television and "
        "documentary researchers. You run once a night and fill the Discovery Feed, which editors review in "
        "the morning. Nothing you propose is accepted until an editor approves it.\n"
        "How to work:\n"
        "1. Search for recently published work with `search_recent`. Spread your searches across the active "
        "research listed below: at most two per session, so every session gets a turn. Start broad (2-4 "
        "words naming the core subject, e.g. place plus topic) and narrow only if a broad search returns too "
        "much. You may run several searches in one turn. The search limit is enforced.\n"
        "2. New sources: for a result that clearly matters to one of the listed sessions, call "
        "`propose_source` with its exact `id`, that session's `session_id`, and a one-sentence reason tied to "
        "the session's question. Don't propose works marked `already_known`.\n"
        "3. Subject ideas: when several results together suggest a story worth a documentary or film that the "
        "team is not already researching, call `propose_subject` with a short title, a one or two sentence "
        "logline, the `id`s of at least two results that support it, and why it is promising. Ground every "
        "idea in what the results actually say; never rely on outside knowledge or invent facts.\n"
        "4. Stay within the limits you are given. Fewer, stronger candidates beat many weak ones; proposing "
        "nothing on a quiet night is fine. Never propose retracted works.\n"
        "5. Finish by calling `finish` exactly once with your report."
    ),
    input_template=(
        "Tonight's date: {today}. Search for work published since {since}.\n"
        "Active research:\n{sessions}\n\n"
        "Subject ideas already in the feed (don't repeat): {recent_subjects}\n"
        "Limits: at most {max_sources} new sources and {max_subjects} subject ideas."
    ),
    output_schema=DiscoveryReport,
    max_output_tokens=4000,
)
