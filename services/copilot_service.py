"""Research Copilot (AI-native Phase 2): ask questions about a research session and get answers
built only from what the team has recorded: its evidence and claims.

How an answer is made:
1. **Retrieve** (no model call): keyword search over the session's evidence (excerpt, notes,
   source title) and claims, ranked by how many of the question's terms each record matches.
   A small session is given in full. The evidence behind each selected claim comes along, so a
   claim citation always rests on recorded evidence.
2. **Answer**: one streamed model call (versioned prompt ``copilot_answer``) with those records,
   each labelled ``[E<id>]`` or ``[C<id>]``, and the last few exchanges for follow-up questions.
3. **Check every sentence in code** (``copilot_grounding``) as it arrives. A sentence is shown
   only if it cites a record given this turn, or says "Not found…". Others are removed and
   counted. If nothing survives, the answer is a "not found" sentence.
4. **Store** the question and the checked answer (with a snapshot of the cited records) in
   ``copilot_messages``. The model call is logged in ``ai_usage_logs`` like every other call.

When nothing in the session matches, no model call is made at all.

Conversations are private: each person sees only their own, per session. Asking needs the
``research.write`` permission (the same as other AI assistance). One answer at a time per person.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy import func, select

from core.access import Actor, current_actor, requires
from core.database import session_scope
from core.enums import CopilotMessageStatus, CopilotRole
from core.exceptions import AIBudgetExceededError, AIConfigurationError, AIError, ResearchRoomError
from core.logging_config import get_logger
from core.models import Claim, CopilotMessage, Evidence, SessionSource
from prompts.copilot import COPILOT_ANSWER, NOT_FOUND_PREFIX
from schemas.evidence import ClaimDetail, EvidenceItem
from services import evidence_service, llm_service, rate_limit_service, research_service
from services.copilot_grounding import CITED, NOT_FOUND, REMOVED, Sentence, SentenceStream, check
from services.evidence_service import RuleViolation
from services.llm_service import LLMService, StreamedText

log = get_logger("copilot")

MIN_MESSAGE_CHARS = 3
MAX_MESSAGE_CHARS = 1000
MAX_EVIDENCE = 12          # evidence records given to the model per question…
MAX_LINKED_EXTRA = 6       # …plus up to this many pulled in as the evidence behind selected claims
LINKED_PER_CLAIM = 2
MAX_CLAIMS = 8
EXCERPT_CHARS = 500        # what the model sees of one excerpt
SNAPSHOT_EXCERPT_CHARS = 600
HISTORY_EXCHANGES = 3      # earlier question/answer pairs given for follow-ups
HISTORY_CHARS = 600
MAX_TERMS = 8
ANSWER_LOCK_SECONDS = 180  # an answer "in progress" longer than this was cut off (e.g. a restart)

STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be because been before being
below between both but by can could did do does doing down during each few for from further had has
have having he her here hers him his how i if in into is it its itself just know known me more most
my no nor not now of off on once only or other our ours out over own same she should so some such
than that the their theirs them then there these they this those through to too under until up very
was we were what when where which while who whom why will with would you your yours tell show give
find say said says please does did anything something everything thing things us any much many
evidence claim claims session record records source sources copilot research question answer
""".split())
_WORD = re.compile(r"[\w’'-]+", re.UNICODE)
_SUFFIXES = ("ings", "ing", "ers", "ies", "es", "ed", "s")


# --- Views ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class MessageView:
    id: int
    role: str
    status: str
    content: str
    sentences: list[dict]
    records: dict[str, dict]
    removed: int
    retrieval: dict | None
    error: str | None
    created_at: datetime


@dataclass(frozen=True)
class Corpus:
    evidence: int
    claims: int


@dataclass
class Retrieval:
    terms: list[str]
    records: dict[str, dict]            # key ("E14", "C7") -> snapshot shown to people
    prompt_lines: list[str]
    evidence_total: int
    claims_total: int
    evidence_matched: int = 0
    claims_matched: int = 0
    whole_session: bool = False
    by_meaning: int = 0  # records added because they match the question's meaning (Phase 6)

    @property
    def summary(self) -> dict:
        return {"terms": self.terms, "evidence": sum(1 for k in self.records if k[0] == "E"),
                "claims": sum(1 for k in self.records if k[0] == "C"),
                "evidence_total": self.evidence_total, "claims_total": self.claims_total,
                "whole_session": self.whole_session, "by_meaning": self.by_meaning}


@dataclass(frozen=True)
class Prepared:
    """A validated question, ready to answer (``answer`` must run as the same person)."""

    research_session_id: int
    message: str
    actor: Actor
    lock_key: str


# --- Reading --------------------------------------------------------------------------------


def corpus(research_session_id: int) -> Corpus:
    """How many evidence records and claims the Copilot can draw on for this session."""
    with session_scope() as s:
        evidence = s.scalar(
            select(func.count(func.distinct(Evidence.id))).select_from(Evidence)
            .join(SessionSource, SessionSource.source_id == Evidence.source_id)
            .where(SessionSource.research_session_id == research_session_id)) or 0
        claims = s.scalar(select(func.count()).select_from(Claim)
                          .where(Claim.research_session_id == research_session_id)) or 0
    return Corpus(evidence, claims)


def _mine(stmt, actor: Actor):
    return stmt.where(CopilotMessage.created_by.is_(None) if actor.user_id is None
                      else CopilotMessage.created_by == actor.user_id)


def conversation(research_session_id: int, limit: int = 200) -> list[MessageView]:
    """The current person's own conversation about this session, oldest first."""
    actor = current_actor()
    if actor is None:
        return []
    with session_scope() as s:
        stmt = _mine(select(CopilotMessage).where(CopilotMessage.research_session_id == research_session_id), actor)
        rows = list(s.scalars(stmt.order_by(CopilotMessage.id.desc()).limit(min(limit, 500))))
        return [_view(m) for m in reversed(rows)]


def _view(m: CopilotMessage) -> MessageView:
    d = dict(m.data or {})
    return MessageView(m.id, m.role, m.status, m.content, list(d.get("sentences") or []),
                       dict(d.get("records") or {}), int(d.get("removed") or 0), d.get("retrieval"), m.error,
                       m.created_at)


# --- Retrieval ------------------------------------------------------------------------------


def query_terms(text: str) -> list[str]:
    """Search terms from a question: no stopwords, crudely stemmed so "traders" finds "trade"."""
    terms: list[str] = []
    for word in _WORD.findall((text or "").lower()):
        word = word.strip("’'-_").removesuffix("’s").removesuffix("'s")
        if len(word) < 3 or word in STOPWORDS or (word.isdigit() and len(word) != 4):
            continue
        for suffix in _SUFFIXES:
            if len(word) - len(suffix) >= 4 and word.endswith(suffix):
                word = word[: -len(suffix)]
                break
        if word not in terms:
            terms.append(word)
    return terms[:MAX_TERMS]


def _score(terms: list[str], *parts: str | None) -> int:
    text = " ".join(p for p in parts if p).lower()
    return sum(1 for t in terms if t in text)


def _select(items: list, scores: list[int], limit: int, has_terms: bool, whole: bool) -> tuple[list, int]:
    """Best matches first. A small session is given whole; with no usable terms, the most recent."""
    matched = sum(1 for sc in scores if sc > 0)
    ranked = [it for _, _, it in sorted(zip(scores, range(len(items)), items), key=lambda t: (-t[0], t[1]))]
    if whole:
        return ranked, matched
    if not has_terms:
        return items[:limit], matched  # items arrive newest first
    return [it for sc, it in zip(sorted(scores, reverse=True), ranked) if sc > 0][:limit], matched


def _locator(ev: EvidenceItem) -> str | None:
    if not ev.locator_value:
        return None
    return f"{(ev.locator_type or '').replace('_', ' ')} {ev.locator_value}".strip()


def _clip(text: str | None, limit: int) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _evidence_record(ev: EvidenceItem) -> dict:
    return {"key": f"E{ev.id}", "kind": "evidence", "id": ev.id, "source_id": ev.source_id,
            "source_title": ev.source_title, "excerpt": _clip(ev.excerpt, SNAPSHOT_EXCERPT_CHARS),
            "locator": _locator(ev), "retracted": ev.source_retracted}


def _claim_record(c: ClaimDetail) -> dict:
    return {"key": f"C{c.id}", "kind": "claim", "id": c.id, "text": c.claim_text, "status": c.verification_status,
            "confidence": c.confidence_level,
            "evidence": [{"key": f"E{l.evidence.id}", "relationship": l.relationship} for l in c.links]}


def _evidence_line(ev: EvidenceItem) -> str:
    where = _locator(ev) or "no locator recorded"
    line = f"[E{ev.id}] \"{_clip(ev.excerpt, EXCERPT_CHARS)}\" (source: {_clip(ev.source_title, 160)}; {where})"
    if ev.notes:
        line += f" Researcher's note: {_clip(ev.notes, 200)}"
    if ev.source_retracted:
        line += " WARNING: this source is retracted; do not rely on it."
    return line


def _claim_line(c: ClaimDetail, given: set[int]) -> str:
    status = c.verification_status.replace("_", " ")
    line = f"[C{c.id}] Claim, status {status}, confidence {c.confidence_level.replace('_', ' ')}: {_clip(c.claim_text, 400)}"
    links = [f"E{l.evidence.id} {l.relationship.replace('_', ' ')}" for l in c.links if l.evidence.id in given]
    return line + (f" Linked evidence: {', '.join(links)}." if links else " No linked evidence.")


def retrieve(research_session_id: int, message: str, previous_question: str | None = None) -> Retrieval:
    terms = query_terms(message)
    if len(terms) < 2 and previous_question:  # "and after that?" leans on the last question
        terms += [t for t in query_terms(previous_question) if t not in terms]
        terms = terms[:MAX_TERMS]
    evidence = evidence_service.session_evidence(research_session_id)  # newest first
    claims = evidence_service.session_claims(research_session_id)
    by_id = {ev.id: ev for ev in evidence}
    # Decided for the session as a whole: a big evidence set with one claim must not send that
    # claim (and its evidence) regardless of the question.
    whole = len(evidence) <= MAX_EVIDENCE and len(claims) <= MAX_CLAIMS

    ev_scores = [_score(terms, ev.excerpt, ev.notes, ev.source_title) for ev in evidence]
    chosen_ev, ev_matched = _select(evidence, ev_scores, MAX_EVIDENCE, bool(terms), whole)
    cl_scores = [_score(terms, c.claim_text, c.confidence_rationale) for c in claims]
    chosen_cl, cl_matched = _select(claims, cl_scores, MAX_CLAIMS, bool(terms), whole)
    by_meaning = 0
    if not whole:  # a big session: also take records close in meaning that share no words with the question
        chosen_ev, n_ev = _add_by_meaning(chosen_ev, by_id, research_session_id, message, "evidence", MAX_EVIDENCE,
                                          MEANING_EVIDENCE)
        chosen_cl, n_cl = _add_by_meaning(chosen_cl, {c.id: c for c in claims}, research_session_id, message, "claim",
                                          MAX_CLAIMS, MEANING_CLAIMS)
        by_meaning = n_ev + n_cl

    given = {ev.id for ev in chosen_ev}
    extra = 0
    for c in chosen_cl:  # the evidence behind a claim comes with it
        for link in sorted(c.links, key=lambda l: l.relationship not in ("supports", "contradicts"))[:LINKED_PER_CLAIM]:
            ev = by_id.get(link.evidence.id)
            if ev is not None and ev.id not in given and extra < MAX_LINKED_EXTRA:
                chosen_ev.append(ev)
                given.add(ev.id)
                extra += 1

    records = {f"E{ev.id}": _evidence_record(ev) for ev in chosen_ev}
    records.update({f"C{c.id}": _claim_record(c) for c in chosen_cl})
    lines = [_evidence_line(ev) for ev in chosen_ev] + [_claim_line(c, given) for c in chosen_cl]
    return Retrieval(terms, records, lines, len(evidence), len(claims), ev_matched, cl_matched, whole_session=whole,
                     by_meaning=by_meaning)


MEANING_EVIDENCE = 4   # at most this many evidence records added by meaning…
MEANING_CLAIMS = 3     # …and claims, within the usual totals


def _add_by_meaning(chosen: list, by_id: dict, research_session_id: int, message: str, kind: str, total: int,
                    most: int) -> tuple[list, int]:
    """Records close in meaning to the question that keyword search didn't pick, replacing the
    weakest keyword picks if needed. Nothing changes when search by meaning is off."""
    from services import embedding_service

    picked = {r.id for r in chosen}
    extra = [by_id[m.ref_id] for m in embedding_service.nearest(message, (kind,), research_session_id=research_session_id,
                                                                 limit=most + len(picked))
             if m.ref_id in by_id and m.ref_id not in picked][:most]
    if not extra:
        return chosen, 0
    return chosen[:max(0, total - len(extra))] + extra, len(extra)


def _search_note(r: Retrieval) -> str:
    if r.whole_session:
        return f"all {r.evidence_total} evidence records and {r.claims_total} claims in this session"
    terms = ", ".join(r.terms) or "(no search terms: most recent records)"
    note = (f"keyword search for {terms}: {r.summary['evidence']} of {r.evidence_total} evidence records and "
            f"{r.summary['claims']} of {r.claims_total} claims")
    return note + (f"; {r.by_meaning} of them found by meaning rather than shared words" if r.by_meaning else "")


# --- Asking ---------------------------------------------------------------------------------

_active: dict[str, float] = {}
_active_lock = threading.Lock()


def _acquire(key: str) -> None:
    now = time.monotonic()
    with _active_lock:
        started = _active.get(key)
        if started is not None and now - started < ANSWER_LOCK_SECONDS:
            raise RuleViolation("The Copilot is still answering your last question. Wait for it to finish.")
        _active[key] = now


def _release(key: str) -> None:
    with _active_lock:
        _active.pop(key, None)


@requires("research.write")
def begin(research_session_id: int, message: str) -> Prepared:
    """Validate a question before any answer starts. Raises (with a safe message) when the
    session doesn't exist, the question is empty or too long, or an answer is already running."""
    message = " ".join((message or "").split())
    if len(message) < MIN_MESSAGE_CHARS:
        raise RuleViolation("Ask a question (at least a few words).")
    if len(message) > MAX_MESSAGE_CHARS:
        raise RuleViolation(f"Keep questions under {MAX_MESSAGE_CHARS:,} characters.")
    research_service.get_session(research_session_id)  # NotFoundError → 404
    rate_limit_service.count(rate_limit_service.AI)  # P0 T12: per-person rate limit
    status = llm_service.ai_status()
    if status.state == "not_configured":
        raise AIConfigurationError("AI is not configured")
    if status.state == "limit_reached":
        raise AIBudgetExceededError(status.message)
    actor = current_actor()
    key = actor.email.lower()
    _acquire(key)
    return Prepared(research_session_id, message, actor, key)


def answer(prepared: Prepared, llm: LLMService | None = None) -> Iterator[tuple[str, dict]]:
    """Answer a prepared question, yielding ``(event, data)`` as it goes:

    - ``question``  the stored question
    - ``retrieval`` what was searched and the records the answer may cite
    - ``sentence``  each checked sentence that passed (``removed`` ones are never sent)
    - ``done``      the stored answer; or ``error`` (a safe message, and the stored failed answer)

    Must run as the person who asked. Always releases that person's "answering" lock.
    """
    try:
        actor = current_actor()
        if actor is None or actor.email.lower() != prepared.lock_key:
            raise ResearchRoomError("A Copilot answer must run as the person who asked.")
        yield from _answer(prepared, llm or LLMService())
    finally:
        _release(prepared.lock_key)


def _answer(p: Prepared, llm: LLMService) -> Iterator[tuple[str, dict]]:
    sid = p.research_session_id
    history = conversation(sid, limit=HISTORY_EXCHANGES * 2)
    previous = next((m.content for m in reversed(history) if m.role == CopilotRole.PERSON.value), None)
    question = _store(sid, CopilotRole.PERSON, p.message)
    yield "question", asdict(question)

    found = retrieve(sid, p.message, previous)
    yield "retrieval", {**found.summary, "records": found.records}

    kept: list[Sentence] = []
    removed: list[Sentence] = []
    invented: set[str] = set()

    def judge(units: list[str]) -> Iterator[tuple[str, dict]]:
        for unit in units:
            sentence = check(unit, set(found.records))
            if sentence is None:
                continue
            invented.update(sentence.invented)
            if sentence.status == REMOVED:
                removed.append(sentence)
                continue
            kept.append(sentence)
            yield "sentence", {"index": len(kept) - 1, **sentence.as_dict()}

    if not found.records:
        why = ("nothing has been recorded in this session yet" if not (found.evidence_total or found.claims_total)
               else f"no recorded evidence or claim matches {_quote_terms(found.terms)}")
        kept.append(Sentence(f"{NOT_FOUND_PREFIX}: {why}.", (), NOT_FOUND))
        yield "sentence", {"index": 0, **kept[0].as_dict()}
        yield "done", {"message": asdict(_finish(sid, kept, removed, invented, found, None))}
        return

    stream = SentenceStream()
    result: StreamedText | None = None
    try:
        for item in llm.stream_text(COPILOT_ANSWER, operation="copilot", research_session_id=sid,
                                    variables=_variables(sid, p.message, history, found)):
            if isinstance(item, StreamedText):
                result = item
            else:
                yield from judge(stream.feed(item))
        yield from judge(stream.flush())
    except AIError as exc:
        failed = _finish(sid, kept, removed, invented, found, None, error=exc.user_message)
        yield "error", {"message": exc.user_message, "answer": asdict(failed)}
        return

    if not kept:  # nothing survived the check: say so rather than show uncited text
        kept.append(Sentence(f"{NOT_FOUND_PREFIX}: the answer could not be tied to the records found, so it "
                             "was not shown.", (), NOT_FOUND))
        yield "sentence", {"index": 0, **kept[0].as_dict()}
    stored = _finish(sid, kept, removed, invented, found, result)
    yield "done", {"message": asdict(stored)}


def _quote_terms(terms: list[str]) -> str:
    return "“" + ", ".join(terms) + "”" if terms else "the question"


def _variables(sid: int, message: str, history: list[MessageView], found: Retrieval) -> dict[str, str]:
    detail = research_service.get_session(sid)
    lines = []
    for m in history:
        who = "Person" if m.role == CopilotRole.PERSON.value else "Copilot"
        if m.status == CopilotMessageStatus.COMPLETED.value and m.content:
            lines.append(f"{who}: {_clip(m.content, HISTORY_CHARS)}")
    return {"title": detail.title, "question": detail.research_question, "history": "\n".join(lines) or "(none)",
            "search_note": _search_note(found), "records": "\n".join(found.prompt_lines), "message": message}


def _store(sid: int, role: CopilotRole, content: str, *, status: CopilotMessageStatus = CopilotMessageStatus.COMPLETED,
           data: dict | None = None, error: str | None = None, ai_usage_log_id: int | None = None) -> MessageView:
    actor = current_actor()
    with session_scope() as s:
        m = CopilotMessage(research_session_id=sid, created_by=actor.user_id if actor else None, role=role.value,
                           status=status.value, content=content, data=data or {}, error=error,
                           ai_usage_log_id=ai_usage_log_id)
        s.add(m)
        s.flush()
        return _view(m)


def _finish(sid: int, kept: list[Sentence], removed: list[Sentence], invented: set[str], found: Retrieval,
            result: StreamedText | None, *, error: str | None = None) -> MessageView:
    cited = {k for sentence in kept for k in sentence.citations}
    for key in list(cited):  # a cited claim's linked evidence is part of what backs the sentence
        if key.startswith("C"):
            cited.update(e["key"] for e in found.records[key]["evidence"] if e["key"] in found.records)
    content = "\n".join(" ".join([s.text] + [f"[{k}]" for k in s.citations]) for s in kept)
    data = {"sentences": [s.as_dict() for s in kept],
            "records": {k: v for k, v in found.records.items() if k in cited},
            "removed": len(removed), "invented": sorted(invented),
            "retrieval": found.summary}
    if removed or invented:
        log.info("copilot answer in session %s: %s sentence(s) removed, invented ids %s",
                 sid, len(removed), sorted(invented))
    return _store(sid, CopilotRole.COPILOT, content,
                  status=CopilotMessageStatus.FAILED if error else CopilotMessageStatus.COMPLETED,
                  data=data, error=error, ai_usage_log_id=result.usage_log_id if result else None)


__all__ = ["CITED", "NOT_FOUND", "REMOVED", "Corpus", "MessageView", "Prepared", "Retrieval", "answer", "begin",
           "conversation", "corpus", "query_terms", "retrieve"]
