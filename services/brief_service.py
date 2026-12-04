"""Research briefs (Deep research): a short cited report from the quotes read in a run.

1. The quotes are the Reader's evidence proposals from the run: verbatim excerpts already checked
   word for word against their documents, each labelled ``[Q<proposal id>]``.
2. One model call (prompt ``research_brief``) writes sections under ``## …`` headings.
3. Every sentence is checked in code (``copilot_grounding``): kept only if it cites a quote given
   to the model, or begins "Not found in the sources read" (the Gaps section). Others are removed
   and counted. Headings are kept as structure.
4. The brief is stored with a snapshot of each cited quote and its review status at the time.

A brief is a draft: its quotes are unreviewed until a person approves them in the review inbox.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select

from core.access import current_actor, requires
from core.database import session_scope
from core.enums import AgentProposalKind
from core.logging_config import get_logger
from core.models import AgentProposal, ResearchBrief
from prompts.research_brief import RESEARCH_BRIEF
from services import research_service
from services.copilot_grounding import REMOVED, check, split_units
from services.llm_service import LLMService, StreamedText

log = get_logger("brief")

MAX_QUOTES = 24
QUOTE_CHARS = 600


@dataclass(frozen=True)
class BriefView:
    id: int
    research_session_id: int
    run_id: int | None
    title: str
    sections: list[dict]   # [{"heading": str, "sentences": [{"text", "citations", "status", "support", "support_note"}]}]
    quotes: dict[str, dict]
    removed: int
    created_at: datetime
    unsupported: list[dict] = field(default_factory=list)  # sentences the support check removed, with why
    support_check: str = "not_run"   # "done", "partial" (some sentences unchecked), "unavailable", "not_run"


def quotes_from_run(run_id: int) -> list[AgentProposal]:
    with session_scope() as s:
        return list(s.scalars(select(AgentProposal).where(AgentProposal.run_id == run_id,
                                                          AgentProposal.kind == AgentProposalKind.EVIDENCE.value)
                              .order_by(AgentProposal.id)))[:MAX_QUOTES]


def _quote(p: AgentProposal) -> dict:
    d = p.payload or {}
    locator = f"{(d.get('locator_type') or '').replace('_', ' ')} {d.get('locator_value') or ''}".strip()
    return {"key": f"Q{p.id}", "proposal_id": p.id, "excerpt": (d.get("excerpt") or "")[:QUOTE_CHARS],
            "source_title": d.get("source_title"), "source_id": d.get("source_id"), "locator": locator or None,
            "status": p.status}


def _plan_text(research_session_id: int) -> str:
    plan = research_service.latest_plan(research_session_id)
    if plan is None:
        return "(no plan)"
    items = [*(plan.plan.get("objectives") or []), *(plan.plan.get("supporting_questions") or [])]
    return "\n".join(f"- {i if isinstance(i, str) else ' '.join(str(v) for v in dict(i).values())}" for i in items[:12]) \
        or "(no objectives listed)"


CHECK_BATCH = 8           # sentences judged per call
KEEP = {"supports", "partially_supports"}


def support_check(sections: list[dict], quotes: dict[str, dict], research_session_id: int,
                  llm: LLMService) -> tuple[list[dict], list[dict], str]:
    """Judge every cited sentence against the exact quotes it cites (prompt ``brief_support_check``).

    Returns (sections, unsupported, status). Sentences the quotes don't support (contradicts or
    insufficient) are removed from the sections and returned in ``unsupported`` with the reason.
    Partly supported ones stay, labelled. A sentence the check couldn't judge stays, marked
    "unchecked", and the status says so: a brief never claims a check that didn't happen.
    """
    from core.exceptions import AIError
    from prompts.brief_support_check import BRIEF_SUPPORT_CHECK

    cited = [(si, ti, s) for si, sec in enumerate(sections) for ti, s in enumerate(sec["sentences"])
             if s["status"] == "cited"]
    for _, _, s in cited:
        s["support"], s["support_note"] = "unchecked", None
    verdicts: dict[int, tuple[str, str]] = {}
    failed = False
    for start in range(0, len(cited), CHECK_BATCH):
        batch = list(enumerate(cited[start:start + CHECK_BATCH], start=start + 1))
        listing = "\n\n".join(
            f"Sentence {n}: {s['text']}\n" + "\n".join(
                f"  Quote [{k}]: \"{quotes[k]['excerpt']}\" ({(quotes[k]['source_title'] or '')[:100]}; "
                f"{quotes[k]['locator'] or 'no locator'})" for k in s["citations"] if k in quotes)
            for n, (_, _, s) in batch)
        try:
            out = llm.run(BRIEF_SUPPORT_CHECK, operation="deep_research:support_check",
                          research_session_id=research_session_id, sentences=listing).output
        except AIError as exc:
            log.warning("brief support check unavailable: %s", exc.__class__.__name__)
            failed = True
            continue
        wanted = {n for n, _ in batch}
        for c in out.checks:
            if c.sentence in wanted:
                verdicts[c.sentence] = (c.assessment, c.rationale.strip())
    unsupported, drop = [], set()
    for n, (si, ti, s) in enumerate(cited, start=1):
        if n not in verdicts:
            continue
        assessment, rationale = verdicts[n]
        if assessment in KEEP:
            s["support"], s["support_note"] = assessment, (rationale if assessment == "partially_supports" else None)
        else:
            drop.add((si, ti))
            unsupported.append({"section": sections[si]["heading"], "text": s["text"], "citations": s["citations"],
                                "assessment": assessment, "reason": rationale})
    kept = [{"heading": sec["heading"],
             "sentences": [s for ti, s in enumerate(sec["sentences"]) if (si, ti) not in drop]}
            for si, sec in enumerate(sections)]
    kept = [sec for sec in kept if sec["sentences"]]
    if not cited:
        status = "not_run"
    elif len(verdicts) == len(cited):
        status = "done"
    else:
        status = "unavailable" if failed and not verdicts else "partial"
    if unsupported:
        log.info("research brief for session %s: support check removed %s sentence(s)", research_session_id,
                 len(unsupported))
    return kept, unsupported, status


def parse(text: str, allowed: set[str]) -> tuple[list[dict], int]:
    """Sections from the model's text, every sentence checked. Returns (sections, removed)."""
    sections: list[dict] = []
    removed = 0
    current = {"heading": "Findings", "sentences": []}
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("#"):
            if current["sentences"]:
                sections.append(current)
            current = {"heading": stripped.lstrip("#").strip().strip("*") or "Findings", "sentences": []}
            continue
        for unit in split_units(stripped):
            sentence = check(unit, allowed)
            if sentence is None:
                continue
            if sentence.status == REMOVED:
                removed += 1
            else:
                current["sentences"].append(sentence.as_dict())
    if current["sentences"]:
        sections.append(current)
    return sections, removed


@requires("research.write")
def write_brief(research_session_id: int, run_id: int, quote_run_id: int, llm: LLMService | None = None) -> BriefView | None:
    """Write and store a brief from the quotes of ``quote_run_id`` (the Reader's run). None when
    there are no quotes to write from."""
    proposals = quotes_from_run(quote_run_id)
    if not proposals:
        return None
    quotes = {f"Q{p.id}": _quote(p) for p in proposals}
    detail = research_service.get_session(research_session_id)
    lines = [f"[{k}] \"{q['excerpt']}\" (source: {(q['source_title'] or '')[:160]}; {q['locator'] or 'no locator'})"
             for k, q in quotes.items()]
    llm = llm or LLMService()
    text, result = [], None
    for item in llm.stream_text(RESEARCH_BRIEF, operation="deep_research:brief", research_session_id=research_session_id,
                                variables={"question": detail.research_question, "plan": _plan_text(research_session_id),
                                           "count": str(len(quotes)), "quotes": "\n".join(lines)}):
        if isinstance(item, StreamedText):
            result = item
        else:
            text.append(item)
    sections, removed = parse("".join(text), set(quotes))
    sections, unsupported, check = support_check(sections, quotes, research_session_id, llm)
    cited = {k for sec in sections for s in sec["sentences"] for k in s["citations"]}
    cited |= {k for u in unsupported for k in u["citations"]}  # keep the quotes a reviewer needs to see why
    content = "\n\n".join(f"## {sec['heading']}\n" + "\n".join(
        " ".join([s["text"]] + [f"[{k}]" for k in s["citations"]]) for s in sec["sentences"]) for sec in sections)
    if removed:
        log.info("research brief for session %s: %s uncited sentence(s) removed", research_session_id, removed)
    actor = current_actor()
    with session_scope() as s:
        brief = ResearchBrief(research_session_id=research_session_id, run_id=run_id,
                              created_by=actor.user_id if actor else None,
                              title=f"Research brief: {detail.title}"[:300], content=content,
                              data={"sections": sections, "quotes": {k: v for k, v in quotes.items() if k in cited},
                                    "removed": removed, "quotes_given": len(quotes),
                                    "unsupported": unsupported, "support_check": check},
                              ai_usage_log_id=result.usage_log_id if result else None)
        s.add(brief)
        s.flush()
        return _view(brief)


def _view(b: ResearchBrief) -> BriefView:
    d = dict(b.data or {})
    return BriefView(b.id, b.research_session_id, b.run_id, b.title, list(d.get("sections") or []),
                     dict(d.get("quotes") or {}), int(d.get("removed") or 0), b.created_at,
                     list(d.get("unsupported") or []), d.get("support_check") or "not_run")


def briefs(research_session_id: int, limit: int = 10) -> list[BriefView]:
    """A session's briefs, newest first, with each quote's *current* review status."""
    if current_actor() is None:
        return []
    with session_scope() as s:
        rows = list(s.scalars(select(ResearchBrief).where(ResearchBrief.research_session_id == research_session_id)
                              .order_by(ResearchBrief.created_at.desc(), ResearchBrief.id.desc()).limit(limit)))
        views = [_view(b) for b in rows]
        ids = {q["proposal_id"] for v in views for q in v.quotes.values()}
        status = dict(s.execute(select(AgentProposal.id, AgentProposal.status).where(AgentProposal.id.in_(ids))).all()) \
            if ids else {}
    for v in views:
        for q in v.quotes.values():
            q["status"] = status.get(q["proposal_id"], q.get("status"))
    return views


__all__ = ["BriefView", "briefs", "parse", "quotes_from_run", "write_brief"]
