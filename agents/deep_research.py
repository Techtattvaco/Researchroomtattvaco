"""Deep research: one click from a research question to a cited research brief.

A fixed pipeline (predictable, each stage visible on one run timeline), run as one durable
background job acting as the person who started it:

1. **Plan**: reuse the latest plan, or draft one (stored unreviewed).
2. **Find sources**: the Scout searches the catalogue and proposes works, open-access ones only (a
   closed work can't be fetched and read). Starting Deep research is
   the person's decision to accept them, so the run accepts them automatically, with a note saying
   so on each ("Accepted automatically by Deep research run #N").
3. **Fetch full texts**: open-access copies are downloaded and attached as documents (inline).
4. **Read**: code picks the passages most relevant to the plan (forgiving keyword search, plus search
   by meaning when it's on); a structured call copies up to two exact quotes from each. Every quote
   is checked word for word against its passage and stored as an unreviewed evidence proposal.
   (Live runs showed a free-roaming Reader agent searching endlessly and never quoting.)
5. **Write the brief**: sections answering the question, every sentence citing a quote or saying
   "Not found in the sources read" (checked in code).

Nothing is verified: the quotes wait in the review inbox; approved ones become evidence for the
Analyst and the Writer. Between stages the run checks for a stop request. A stage that fails is
noted and the run continues where it can (e.g. no new sources: read the documents already there).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from agents import jobs
from agents.runtime import AgentDefinition, Limits, _stop_requested, create_run, execute_run, record_note
from core.access import requires
from core.database import session_scope
from core.enums import AgentProposalKind, AgentProposalStatus, AgentRunStatus, ExtractionStatus, FullTextStatus
from core.exceptions import AIError, ResearchRoomError
from core.logging_config import get_logger
from core.models import AgentRun, Document, SessionSource, Source
from prompts.research_brief import RESEARCH_BRIEF
from services import brief_service, fulltext_service, proposal_service, research_service

log = get_logger("deep_research")

JOB = "research:deep"
MAX_SOURCES = 8      # works the Scout may propose (and the run accepts)
MAX_SEARCHES = 6
MAX_QUOTES = 12      # quotes the Reader may propose
MAX_FETCH = 12       # sources whose full text the run tries to fetch
MAX_PASSAGES = 16    # passages read for quotes…
PASSAGES_PER_CALL = 4  # …a few at a time
PASSAGE_CHARS = 1800

DEEP_RESEARCH = AgentDefinition(name="deep_research", template=RESEARCH_BRIEF, tools=(),
                                limits=Limits(max_steps=1, max_tokens=200_000, max_seconds=1800))


class _Stopped(Exception):
    pass


@requires("research.write")
def start(research_session_id: int, *, llm=None) -> int:
    """Create the Deep research run and queue it; returns the run id at once."""
    detail = research_service.get_session(research_session_id)
    run_id = create_run(DEEP_RESEARCH, goal=f"Deep research: {detail.research_question}",
                        research_session_id=research_session_id)
    jobs.enqueue(JOB, run_id=run_id, llm=llm, params={"research_session_id": research_session_id})
    return run_id


def _set_run(run_id: int, status: AgentRunStatus, *, summary: str | None = None, error: str | None = None) -> None:
    with session_scope() as s:
        run = s.get(AgentRun, run_id)
        run.status = status.value
        if status == AgentRunStatus.RUNNING:
            run.started_at = datetime.now(timezone.utc)
        else:
            run.finished_at, run.summary, run.error = datetime.now(timezone.utc), summary, error


def _checkpoint(run_id: int) -> None:
    if _stop_requested(run_id):
        raise _Stopped()


def _relevant_passages(sid: int) -> list:
    """The session's passages that come up most often across the plan's themes, supporting
    questions and the research question itself (each query: forgiving keyword search, plus search
    by meaning when it's on). Most frequent first."""
    from services import copilot_service, document_service, embedding_service

    detail = research_service.get_session(sid)
    plan = research_service.latest_plan(sid)
    queries = [*((plan.plan.get("search_themes") or []) if plan else []),
               *((plan.plan.get("supporting_questions") or []) if plan else []), detail.research_question]
    hits: dict[int, list] = {}
    for q in queries[:14]:
        text = q if isinstance(q, str) else " ".join(str(v) for v in dict(q).values())
        terms = " ".join(copilot_service.query_terms(text)[:4])
        for rank, p in enumerate(document_service.search_session_passages(sid, terms, limit=4) if terms else []):
            entry = hits.setdefault(p.chunk_id, [0.0, p])
            entry[0] += 1.0 - rank * 0.1
    for m in embedding_service.nearest(detail.research_question, ("passage",), research_session_id=sid, limit=8):
        if m.ref_id not in hits:
            try:
                hits[m.ref_id] = [0.8, document_service.session_passage(sid, m.ref_id)]
            except ResearchRoomError:
                continue
        else:
            hits[m.ref_id][0] += 0.8
    ranked = sorted(hits.values(), key=lambda e: -e[0])
    return [p for _, p in ranked[:MAX_PASSAGES]]


def _extract_quotes(sid: int, run_id: int, passages: list, llm) -> tuple[int, int]:
    """Copy exact quotes from ``passages``; each becomes an evidence proposal if it is verbatim.
    Returns (kept, discarded)."""
    from prompts.quote_extraction import QUOTE_EXTRACTION
    from services.llm_service import LLMService

    llm = llm or LLMService()
    question = research_service.get_session(sid).research_question
    kept = dropped = 0
    for start in range(0, len(passages), PASSAGES_PER_CALL):
        batch = passages[start:start + PASSAGES_PER_CALL]
        by_id = {p.chunk_id: p for p in batch}
        listing = "\n\n".join(f"[passage_id {p.chunk_id}] ({p.source_title[:120]}, "
                               f"{'page ' + str(p.page_label or p.page_number) if p.page_number else (p.section_reference or 'no page')})\n"
                               f"{' '.join(p.text.split())[:PASSAGE_CHARS]}" for p in batch)
        try:
            out = llm.run(QUOTE_EXTRACTION, operation="deep_research:quotes", research_session_id=sid,
                          question=question, passages=listing).output
        except AIError as exc:
            record_note(run_id, f"Skipped {len(batch)} passages: {exc.user_message}")
            continue
        per_passage: dict[int, int] = {}
        for q in out.quotes:
            if q.passage_id not in by_id or per_passage.get(q.passage_id, 0) >= 2 or kept >= MAX_QUOTES:
                dropped += 1
                continue
            try:
                proposal_service.propose_evidence(run_id, sid, q.passage_id, q.quote, q.reason)
                kept += 1
                per_passage[q.passage_id] = per_passage.get(q.passage_id, 0) + 1
            except ResearchRoomError:  # not word for word, too long, or not in this session
                dropped += 1
    return kept, dropped


def _support_note(brief) -> str:
    """What the support check did to the brief, in plain words (recorded, not the model's account)."""
    partly = sum(1 for sec in brief.sections for x in sec["sentences"] if x.get("support") == "partially_supports")
    unchecked = sum(1 for sec in brief.sections for x in sec["sentences"] if x.get("support") == "unchecked")
    if brief.support_check == "unavailable":
        return "Couldn't check the sentences against their quotes (the AI check was unavailable); they are marked unchecked."
    if brief.support_check == "not_run":
        return "No cited sentences to check against their quotes."
    parts = [f"{len(brief.unsupported)} removed because their quotes don't say that" if brief.unsupported else None,
             f"{partly} marked partly supported" if partly else None,
             f"{unchecked} couldn't be checked" if unchecked else None]
    done = "; ".join(p for p in parts if p) or "every sentence is supported by its quotes"
    return f"Checked every sentence against its quotes: {done}."


def _sources_to_fetch(sid: int) -> list[tuple[int, str]]:
    """Session sources with no readable document and no settled full-text outcome."""
    with session_scope() as s:
        rows = s.execute(select(Source.id, Source.title, Source.fulltext_status)
                         .join(SessionSource, SessionSource.source_id == Source.id)
                         .where(SessionSource.research_session_id == sid)
                         .order_by(SessionSource.created_at.desc())).all()
        have = set(s.scalars(select(Document.source_id).where(
            Document.extraction_status == ExtractionStatus.COMPLETED.value)))
    return [(i, t) for i, t, st in rows if i not in have and st not in (FullTextStatus.NOT_AVAILABLE.value,
                                                                         FullTextStatus.FETCHED.value)][:MAX_FETCH]


@jobs.handler(JOB)
def _deep_research_job(ctx: jobs.JobContext) -> None:
    from agents import scout  # imported here: it registers its own job handler

    sid, run_id, llm = ctx.params["research_session_id"], ctx.run_id, ctx.llm
    _set_run(run_id, AgentRunStatus.RUNNING)
    counts = {"sources": 0, "fetched": 0, "quotes": 0}
    try:
        # 1. Plan
        scout.ensure_plan(sid, run_id, llm)
        _checkpoint(run_id)

        # 2. Find sources
        scout_run = create_run(scout.SCOUT, goal="Deep research: find sources", research_session_id=sid)
        record_note(run_id, f"Searching the catalogue for sources (Scout run #{scout_run})…", event="scout_started",
                    child_run=scout_run)
        inputs = scout._inputs(sid, MAX_SOURCES)
        inputs["scratch"]["max_searches"] = MAX_SEARCHES
        inputs["scratch"]["open_access_only"] = True  # only works whose full text can be fetched and read
        execute_run(scout.SCOUT, scout_run, llm=llm, **inputs)
        found = [p for p in proposal_service.list_proposals(run_id=scout_run)
                 if p.kind == AgentProposalKind.SOURCE.value and p.status == AgentProposalStatus.UNREVIEWED.value]
        with fulltext_service.automatic_off():  # this run fetches the full texts itself, below
            for p in found:
                try:
                    proposal_service.approve(p.id, f"Accepted automatically by Deep research run #{run_id}.")
                    counts["sources"] += 1
                except ResearchRoomError as exc:
                    record_note(run_id, f"Couldn't add “{p.title[:80]}”: {exc.user_message}")
        record_note(run_id, f"Added {counts['sources']} source{'s' if counts['sources'] != 1 else ''} "
                    + ("from the Scout's search." if found else "(the Scout proposed none)."), event="sources_added")
        _checkpoint(run_id)

        # 3. Fetch full texts
        todo = _sources_to_fetch(sid)
        if todo:
            record_note(run_id, f"Looking for open-access full texts of {len(todo)} sources…", event="fetch_started")
        for source_id, title in todo:
            result = fulltext_service.fetch(sid, source_id)
            if result.status == FullTextStatus.FETCHED.value:
                counts["fetched"] += 1
                record_note(run_id, f"Full text attached: {title[:90]}. {result.note}", event="fetched")
            else:
                record_note(run_id, f"No full text for {title[:90]}: {result.note}", event="not_fetched")
            _checkpoint(run_id)

        # 4. Read: code picks the passages; a structured call copies exact quotes from them
        passages = _relevant_passages(sid)
        if not passages:
            record_note(run_id, "There are no readable documents yet, so nothing to quote. Upload PDFs for the "
                        "sources (or approve more sources) and run again.", event="no_documents")
        else:
            docs = len({p.document_id for p in passages})
            record_note(run_id, f"Reading the {len(passages)} most relevant passages from {docs} "
                        f"document{'s' if docs != 1 else ''} and copying exact quotes…", event="reading_started")
            counts["quotes"], dropped = _extract_quotes(sid, run_id, passages, llm)
            record_note(run_id, f"Copied {counts['quotes']} exact quote{'s' if counts['quotes'] != 1 else ''}"
                        + (f"; {dropped} reworded or invalid ones were discarded." if dropped else "."),
                        event="quotes_found")
        _checkpoint(run_id)

        # 5. Brief
        brief = None
        if counts["quotes"]:
            record_note(run_id, "Writing the research brief from the quotes…", event="brief_started")
            brief = brief_service.write_brief(sid, run_id, run_id, llm=llm)
        if brief is not None:
            sentences = sum(len(sec["sentences"]) for sec in brief.sections)
            record_note(run_id, f"Research brief written: {len(brief.sections)} sections, {sentences} sentences, "
                        f"citing {len(brief.quotes)} quotes" + (f"; {brief.removed} uncited sentences removed." if brief.removed else "."),
                        event="brief_ready", brief_id=brief.id)
            record_note(run_id, _support_note(brief), event="support_checked")
            summary = (f"Added {counts['sources']} sources, attached {counts['fetched']} full texts, found "
                       f"{counts['quotes']} quotes and wrote a research brief. Review the quotes to turn them into evidence.")
        else:
            summary = (f"Added {counts['sources']} sources and attached {counts['fetched']} full texts, but found no quotes "
                       "to write a brief from. Upload documents for the sources (or approve more sources) and run again.")
        _set_run(run_id, AgentRunStatus.COMPLETED, summary=summary)
    except _Stopped:
        record_note(run_id, "Stopped by a person.")
        _set_run(run_id, AgentRunStatus.STOPPED, error="Stopped by a person before finishing.")
    except AIError as exc:
        record_note(run_id, exc.user_message)
        _set_run(run_id, AgentRunStatus.FAILED, error=exc.user_message)
    except Exception:
        log.exception("deep research run %s crashed", run_id)
        _set_run(run_id, AgentRunStatus.FAILED, error="Deep research hit an internal error and was stopped.")
