"""Deep research end to end: plan → sources (accepted automatically) → full texts → quotes → a
cited brief. A role-aware fake model plays the planner, the Scout, the Reader and the brief writer;
the catalogue and the full-text downloads are fakes. No network."""

from __future__ import annotations

import json
import re

import pytest

from agents import deep_research, jobs, runtime
from config import load_settings
from core.database import session_scope
from core.models import Source
from integrations import fulltext
from integrations.llm import LLMResult, LLMUsage, StreamEnd, ToolCall, ToolTurn
from schemas.research import ResearchInput
from services import brief_service, proposal_service, research_service, source_service
from services.llm_service import LLMService
from tests.fixtures.documents import PORT_TEXT, make_pdf
from tests.integration.test_agents import PLAN, FakeProvider, candidate

QUOTE = "Ships probably left the port in late August"
BRIEF_TEXT = ("## Sailing season\n"
              "Ships left the port in late August [{q}].\n"
              "The crews were well fed and cheerful.\n"
              "## Gaps\n"
              "Not found in the sources read: how long the return voyage took.")


class PipelineModel:
    """Recognises each agent by the tools it is offered and answers like a well-behaved model."""

    provider = "fake"

    def __init__(self, brief=BRIEF_TEXT, verdicts=None):
        # verdicts: sentence text → support-check assessment (default: every sentence "supports"),
        # or an exception to make the check fail.
        self.brief, self.calls, self.verdicts = brief, [], verdicts or {}

    def generate_structured(self, *, schema, input_text, **kw):
        if schema.__name__ == "BriefSupportCheck":
            self.calls.append("support")
            if isinstance(self.verdicts, Exception):
                raise self.verdicts
            checks = [{"sentence": int(n), "assessment": next((v for t, v in self.verdicts.items() if t in text), "supports"),
                       "rationale": "Judged from the quotes."}
                      for n, text in re.findall(r"Sentence (\d+): ([^\n]*)", input_text)]
            return LLMResult(schema.model_validate({"checks": checks}), "fake-model", "r", LLMUsage(500, 80, 580), 5)
        if schema.__name__ == "QuoteExtraction":  # copy the quote from every passage that contains it
            self.calls.append("quotes")
            ids = [int(i) for i, text in re.findall(r"\[passage_id (\d+)\][^\n]*\n([^\[]*)", input_text) if QUOTE in text]
            out = {"quotes": [{"passage_id": i, "quote": QUOTE, "reason": "Gives the sailing month."} for i in ids]
                   + [{"passage_id": ids[0], "quote": "Ships certainly sailed in August", "reason": "Reworded."}] if ids else []}
            return LLMResult(schema.model_validate(out), "fake-model", "r", LLMUsage(900, 100, 1000), 5)
        self.calls.append("plan")
        return LLMResult(schema.model_validate(PLAN), "fake-model", "r", LLMUsage(900, 100, 1000), 5)

    def generate_with_tools(self, *, input_items, tools, instructions, **kw):
        names = {t.name for t in tools}
        outputs = [json.loads(i["output"]) for i in input_items if i.get("type") == "function_call_output"]
        reader = "search_passages" in names or "Reader" in instructions
        self.calls.append("reader" if reader else "scout")
        if names == {"finish"} or len(outputs) >= 2:
            report = ({"summary": "Read and quoted.", "documents_read": ["port.pdf"], "gaps": []} if reader
                      else {"summary": "Proposed two works.", "queries_tried": ["monsoon trade"], "gaps": []})
            calls = [ToolCall("f", "finish", json.dumps(report))]
        elif reader and not outputs:
            calls = [ToolCall("r1", "search_passages", json.dumps({"query": "August", "document_id": None}))]
        elif reader:
            passage = outputs[0]["results"][0]["passage_id"]
            calls = [ToolCall("r2", "propose_evidence", json.dumps(
                {"passage_id": passage, "quote": QUOTE, "reason": "Gives the sailing month."}))]
        elif not outputs:
            calls = [ToolCall("s1", "search_sources", json.dumps({"query": "monsoon trade"}))]
        else:
            calls = [ToolCall("p1", "propose_source", json.dumps({"source_id": "W1", "reason": "Core study."})),
                     ToolCall("p2", "propose_source", json.dumps({"source_id": "W2", "reason": "Context."}))]
        items = tuple({"type": "function_call", "call_id": c.call_id, "name": c.name, "arguments": c.arguments} for c in calls)
        return ToolTurn(tuple(calls), None, items, "fake-model", "r", LLMUsage(900, 100, 1000), 5)

    def stream_text(self, *, input_items, **kw):
        self.calls.append("brief")
        quote = re.search(r"\[(Q\d+)\]", input_items[0]["content"]).group(1)
        text = self.brief.format(q=quote)
        for i in range(0, len(text), 7):
            yield text[i:i + 7]
        yield StreamEnd("fake-model", "r", LLMUsage(900, 100, 1000), 5)


@pytest.fixture
def world(monkeypatch, migrated_db):
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    provider = FakeProvider([candidate(1, is_open_access=True), candidate(2, is_open_access=True)])
    monkeypatch.setattr(source_service, "get_provider", lambda key="openalex": provider)
    pdf = make_pdf([PORT_TEXT])
    monkeypatch.setattr(fulltext, "open_access_links", lambda **kw: fulltext.LinkReport(
        links=[fulltext.Link(f"https://oa.example/{kw.get('openalex_id')}.pdf", "pdf", "OpenAlex: Repo", "cc-by")],
        is_open_access=True))
    monkeypatch.setattr(fulltext, "safe_download", lambda url, max_bytes: fulltext.Downloaded(url, "application/pdf", pdf))
    sid = research_service.create_session(ResearchInput(title="Monsoon trade", research_question="How did monsoons shape trade?"))
    return type("World", (), dict(sid=sid, settings=load_settings()))


def deep(world, model=None):
    model = model or PipelineModel()
    run_id = deep_research.start(world.sid, llm=LLMService(model, world.settings))
    jobs.dispatcher().drain(timeout=30)
    return runtime.get_run(run_id), model


def notes(run):
    return [s.data.get("event") for s in run.steps if s.data.get("event")]


def test_one_click_from_question_to_a_cited_brief(world):
    run, model = deep(world)
    assert run.status == "completed" and run.agent == "deep_research", run.error
    assert notes(run) == ["plan_started", "plan_ready", "scout_started", "sources_added", "fetch_started",
                          "fetched", "fetched", "reading_started", "quotes_found", "brief_started", "brief_ready",
                          "support_checked"]
    assert model.calls[0] == "plan" and "quotes" in model.calls and model.calls[-2:] == ["brief", "support"]
    assert "reworded or invalid" in run.steps[[s.data.get("event") for s in run.steps].index("quotes_found")].data["message"]

    # Sources were accepted on the person's behalf, with a note saying so, and their full texts attached.
    proposals = [p for p in proposal_service.list_proposals(research_session_id=world.sid) if p.kind == "source"]
    assert {p.status for p in proposals} == {"approved"}
    assert all(f"Deep research run #{run.id}" in (p.review_note or "") for p in proposals)
    views = source_service.session_sources(world.sid)
    assert len(views) == 2 and {v.fulltext_status for v in views} == {"fetched"}

    # Quotes stay unreviewed; the brief cites them and lost its uncited sentence.
    quotes = [p for p in proposal_service.list_proposals(research_session_id=world.sid) if p.kind == "evidence"]
    assert quotes and {q.status for q in quotes} == {"unreviewed"}
    [brief] = brief_service.briefs(world.sid)
    assert [s["heading"] for s in brief.sections] == ["Sailing season", "Gaps"]
    [sentence] = brief.sections[0]["sentences"]
    cited = sentence["citations"][0]
    assert sentence["text"] == "Ships left the port in late August." and cited in {f"Q{q.id}" for q in quotes}
    assert brief.sections[1]["sentences"][0]["status"] == "not_found"
    assert brief.removed == 1 and "well fed" not in json.dumps(brief.sections)
    assert brief.quotes[cited]["excerpt"] == QUOTE and "brief" in run.summary


def test_quote_status_follows_review(world):
    deep(world)
    [before] = brief_service.briefs(world.sid)
    key = next(iter(before.quotes))
    assert before.quotes[key]["status"] == "unreviewed"
    proposal_service.approve(before.quotes[key]["proposal_id"])
    [after] = brief_service.briefs(world.sid)
    assert after.quotes[key]["status"] == "approved"


def test_no_full_texts_means_no_brief_and_no_reader_call(world, monkeypatch):
    monkeypatch.setattr(fulltext, "open_access_links", lambda **kw: fulltext.LinkReport(links=[], is_open_access=False))
    run, model = deep(world)
    assert run.status == "completed" and "found no quotes" in run.summary
    assert "no_documents" in notes(run) and "quotes" not in model.calls and "brief" not in model.calls
    assert brief_service.briefs(world.sid) == []
    with session_scope() as s:
        assert {src.fulltext_status for src in s.query(Source)} == {"not_available"}


def test_a_stop_request_is_honoured_between_stages(world, monkeypatch):
    from services import fulltext_service

    real = fulltext_service.fetch

    def stop_then_fetch(sid, source_id):  # a person presses Stop while full texts are being fetched
        runtime.request_stop(next(r.id for r in runtime.list_runs() if r.agent == "deep_research"))
        return real(sid, source_id)

    monkeypatch.setattr(fulltext_service, "fetch", stop_then_fetch)
    run, model = deep(world)
    assert run.status == "stopped" and "quotes" not in model.calls


def test_brief_parse_keeps_headings_and_checks_every_sentence():
    sections, removed = brief_service.parse(
        "## One\nA fact [Q1]. An invented one [Q9].\nNo citation here.\n## Gaps\nNot found in the sources read: X.",
        {"Q1"})
    assert [s["heading"] for s in sections] == ["One", "Gaps"]
    assert [x["text"] for x in sections[0]["sentences"]] == ["A fact."] and removed == 2


def test_deep_research_over_http(world, monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import create_app

    model = PipelineModel()
    real_start = deep_research.start
    monkeypatch.setattr(deep_research, "start", lambda sid, llm=None: real_start(sid, llm=LLMService(model, world.settings)))
    client = TestClient(create_app())
    r = client.post(f"/api/v1/research/sessions/{world.sid}/agents/deep")
    assert r.status_code == 200 and r.json()["run"]["agent"] == "deep_research"
    jobs.dispatcher().drain(timeout=30)
    briefs = client.get(f"/api/v1/research/sessions/{world.sid}/briefs").json()
    assert len(briefs) == 1 and briefs[0]["sections"][0]["heading"] == "Sailing season"


def test_deep_research_only_takes_open_access_works(world, monkeypatch):
    provider = FakeProvider([candidate(1, is_open_access=False), candidate(2, is_open_access=True)])
    monkeypatch.setattr(source_service, "get_provider", lambda key="openalex": provider)
    run, _ = deep(world)
    scout_run = next(r for r in runtime.list_runs() if r.agent == "scout")
    results = [s.data["result"] for s in scout_run.steps if s.tool_name == "propose_source"]
    assert any("open-access full text" in r for r in results)  # W1 refused, with a reason
    assert [v.external_id for v in source_service.session_sources(world.sid)] == ["W2"]


# --- The support check: does each sentence say only what its quotes say? ---------------------

OVERREACH = ("## Sailing season\n"
             "Ships left the port in late August [{q}].\n"
             "The monsoon decided every merchant's fortune [{q}].\n"
             "Departures were usually in late summer [{q}].\n"
             "## Gaps\n"
             "Not found in the sources read: how long the return voyage took.")


def test_sentences_their_quotes_dont_support_are_removed_with_the_reason(world):
    model = PipelineModel(brief=OVERREACH, verdicts={"every merchant": "insufficient", "late summer": "partially_supports"})
    run, _ = deep(world, model)
    [brief] = brief_service.briefs(world.sid)
    kept = brief.sections[0]["sentences"]
    assert [s["text"] for s in kept] == ["Ships left the port in late August.", "Departures were usually in late summer."]
    assert [s["support"] for s in kept] == ["supports", "partially_supports"]
    assert kept[0]["support_note"] is None and kept[1]["support_note"] == "Judged from the quotes."
    assert brief.support_check == "done"
    [gone] = brief.unsupported
    assert gone["text"] == "The monsoon decided every merchant's fortune." and gone["assessment"] == "insufficient"
    assert gone["reason"] and gone["section"] == "Sailing season"
    assert all(k in brief.quotes for k in gone["citations"])  # the reviewer can still see the quote
    note = next(s.data["message"] for s in run.steps if s.data.get("event") == "support_checked")
    assert note == ("Checked every sentence against its quotes: 1 removed because their quotes don't say that; "
                    "1 marked partly supported.")


def test_gap_sentences_are_not_checked(world):
    model = PipelineModel()
    deep(world, model)
    [brief] = brief_service.briefs(world.sid)
    gap = brief.sections[-1]["sentences"][0]
    assert gap["status"] == "not_found" and "support" not in gap
    assert model.calls.count("support") == 1


def test_an_unavailable_check_leaves_sentences_marked_unchecked(world):
    from core.exceptions import AIRateLimitError

    run, _ = deep(world, PipelineModel(verdicts=AIRateLimitError("429")))
    assert run.status == "completed"
    [brief] = brief_service.briefs(world.sid)
    assert brief.support_check == "unavailable" and brief.unsupported == []
    assert brief.sections[0]["sentences"][0]["support"] == "unchecked"
    note = next(s.data["message"] for s in run.steps if s.data.get("event") == "support_checked")
    assert "Couldn't check" in note and "unchecked" in note


def test_a_section_left_empty_by_the_check_is_dropped():
    from services.brief_service import support_check

    class Judge:
        def run(self, template, **kw):
            from prompts.brief_support_check import BriefSupportCheck

            checks = [{"sentence": 1, "assessment": "contradicts", "rationale": "The quote says September."}]
            return type("R", (), {"output": BriefSupportCheck.model_validate({"checks": checks})})()

    sections = [{"heading": "Dates", "sentences": [{"text": "Ships left in August.", "citations": ["Q1"], "status": "cited"}]},
                {"heading": "Gaps", "sentences": [{"text": "Not found in the sources read: X.", "citations": [], "status": "not_found"}]}]
    quotes = {"Q1": {"excerpt": "Ships left in September.", "source_title": "Ledger", "locator": "page 2"}}
    kept, unsupported, status = support_check(sections, quotes, 1, Judge())
    assert [s["heading"] for s in kept] == ["Gaps"] and status == "done"
    assert unsupported[0]["assessment"] == "contradicts" and unsupported[0]["reason"] == "The quote says September."
