"""The Reader agent: search and read a session's documents and propose verbatim evidence quotes.

Tools (each runs as the person who started the run):
- ``search_passages`` → keyword search over passages of the session's documents.
- ``read_passage``    → one passage in full (only passages of the session's documents).
- ``propose_evidence``→ ``proposal_service.propose_evidence`` (stored as unreviewed).

Enforced in code, not left to the prompt:
- Only passages the Reader found or read in this run can be quoted.
- A quote must appear verbatim in its passage; the locator comes from the passage.
- Search, read and proposal limits.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from agents.runtime import AgentDefinition, Limits, RunContext, Tool, create_run, execute_in_background
from core.access import requires
from prompts.reader_agent import READER_AGENT
from services import document_service, proposal_service, research_service
from services.evidence_service import RuleViolation

MAX_PROPOSALS = 6
MAX_SEARCHES = 8
MAX_READS = 10
SEARCH_LIMIT = 5
SNIPPET_CHARS = 280      # what a search result shows of each passage
PASSAGE_CHARS = 2500     # what read_passage returns
MAX_DOCUMENTS = 20


class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(description="1-4 keywords; every word must appear in the passage.")
    document_id: int | None = Field(description="Limit to one document's id, or null for all documents.")


class ReadArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passage_id: int = Field(description="The `passage_id` of a passage returned by search_passages in this run.")


class ProposeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passage_id: int = Field(description="The passage the quote comes from (found or read in this run).")
    quote: str = Field(description="Exact words copied from the passage; may be shortened, never reworded.")
    reason: str = Field(description="One sentence: how this quote bears on the research question.")


def _where(p: document_service.SessionPassage) -> str:
    kind, value = p.locator
    return f"{kind} {value}"


def _search(ctx: RunContext, args: SearchArgs) -> dict:
    query = " ".join(args.query.split())[:120]
    if not query:
        return {"error": "Empty query."}
    done, limit = ctx.scratch.get("searches", 0), ctx.scratch.get("max_searches", MAX_SEARCHES)
    if done >= limit:
        raise RuleViolation(f"Search limit reached ({limit}). Propose from what you have, then call finish.")
    ctx.scratch["searches"] = done + 1
    passages = document_service.search_session_passages(ctx.research_session_id, query, args.document_id,
                                                        limit=SEARCH_LIMIT)
    seen = ctx.scratch.setdefault("seen", set())
    results = []
    for p in passages:
        seen.add(p.chunk_id)
        text = " ".join(p.text.split())
        results.append({"passage_id": p.chunk_id, "document_id": p.document_id, "where": _where(p),
                        "text": text[:SNIPPET_CHARS] + ("…" if len(text) > SNIPPET_CHARS else "")})
    if not results:
        return {"query": query, "results": [], "hint": "No passage contains any of these words. Try other words."}
    return {"query": query, "results": results}


def _read(ctx: RunContext, args: ReadArgs) -> dict:
    if args.passage_id not in ctx.scratch.get("seen", set()):
        raise RuleViolation("Unknown passage. Only read passages returned by search_passages in this run.")
    done = ctx.scratch.get("reads", 0)
    if done >= MAX_READS:
        raise RuleViolation(f"Read limit reached ({MAX_READS}). Propose from what you have, then call finish.")
    ctx.scratch["reads"] = done + 1
    p = document_service.session_passage(ctx.research_session_id, args.passage_id)
    ctx.scratch.setdefault("read", set()).add(p.chunk_id)
    return {"passage_id": p.chunk_id, "source": p.source_title[:200], "where": _where(p),
            "text": p.text[:PASSAGE_CHARS], "truncated": len(p.text) > PASSAGE_CHARS}


def _propose(ctx: RunContext, args: ProposeArgs) -> dict:
    if args.passage_id not in ctx.scratch.get("seen", set()):
        raise RuleViolation("Unknown passage. Only quote passages found by search_passages in this run.")
    proposed = ctx.scratch.setdefault("proposed", set())
    key = (args.passage_id, document_service.normalise_quote(args.quote))
    if key not in proposed and len(proposed) >= ctx.scratch.get("max_proposals", MAX_PROPOSALS):
        raise RuleViolation("Proposal limit reached. Call finish with your report.")
    p = proposal_service.propose_evidence(ctx.run_id, ctx.research_session_id, args.passage_id, args.quote,
                                          args.reason)
    proposed.add(key)
    return {"proposal_id": p.id, "status": p.status, "where": p.title}


READER = AgentDefinition(
    name="reader",
    template=READER_AGENT,
    tools=(
        Tool("search_passages", "Keyword search over the session's documents. Returns up to 5 passages with ids.",
             SearchArgs, _search),
        Tool("read_passage", "Read one passage in full (only passages returned by your searches).", ReadArgs, _read),
        Tool("propose_evidence", "Propose an exact quote from a passage as evidence for a person to review. "
             "Never records or verifies anything.", ProposeArgs, _propose),
    ),
    # Passages are long, and providers meter tokens per minute: more room than the Scout.
    limits=Limits(max_steps=12, max_tokens=60_000, max_seconds=150),
)


def _inputs(research_session_id: int, max_proposals: int) -> dict:
    detail = research_service.get_session(research_session_id)
    plan = research_service.latest_plan(research_session_id)
    supporting = "; ".join((plan.plan.get("supporting_questions") or [])[:8]) if plan else ""
    docs = [d for d in document_service.session_documents(research_session_id)
            if d.status == "completed" and d.chunk_count][:MAX_DOCUMENTS]
    if not docs:
        raise RuleViolation("There are no readable documents in this research yet. Upload a PDF or Word "
                            "document to one of its sources first.")
    listing = "\n".join(f"- document_id {d.id}: {d.source_title[:150]} ({d.filename}; "
                        f"{d.page_count or '?'} pages, {d.chunk_count} passages)" for d in docs)
    return dict(variables={"title": detail.title, "question": detail.research_question,
                           "supporting": supporting or "(no plan)", "documents": listing,
                           "max_proposals": str(max_proposals)},
                scratch={"max_proposals": max_proposals})


@requires("research.write")
def start_reader(research_session_id: int, *, max_proposals: int = MAX_PROPOSALS, limits: Limits | None = None,
                 llm=None) -> int:
    """Create the Reader's run and execute it in the background; returns the run id at once.

    Raises before starting when the session has no readable documents.
    """
    max_proposals = max(1, min(max_proposals, 12))
    inputs = _inputs(research_session_id, max_proposals)
    detail = research_service.get_session(research_session_id)
    run_id = create_run(READER, goal=f"Read the documents and propose evidence for: {detail.research_question}",
                        research_session_id=research_session_id, limits=limits)
    execute_in_background(READER, run_id, llm=llm, **inputs)
    return run_id
