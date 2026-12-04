"""The Reader agent: search and read session documents, propose verbatim evidence; people approve."""

from __future__ import annotations

import threading

import pytest

from agents.reader import READER, start_reader
from agents.runtime import create_run, execute_run, get_run
from integrations.sources.openalex import normalize_work
from schemas.research import ResearchInput
from services import document_service as docs
from services import evidence_service, proposal_service, research_service, source_service
from services.evidence_service import RuleViolation
from services.research_service import NotFoundError
from tests.fixtures.documents import PORT_TEXT, make_pdf
from tests.fixtures.openalex import work
from tests.integration.test_agents import call, llm

FINISH = call("finish", {"summary": "Read the port document.", "documents_read": ["port.pdf"], "gaps": []})
QUOTE = "Ships probably left the port in late August"


@pytest.fixture
def ai(monkeypatch, migrated_db):
    from config import load_settings

    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    return load_settings()


@pytest.fixture
def session_with_doc(migrated_db):
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="When did ships leave Calicut?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    doc = docs.upload_document(sid, src, "port.pdf", make_pdf(["Front matter.", PORT_TEXT]))
    [chunk] = [c for c in docs.document_chunks(doc.document_id) if "August" in c.text]
    return sid, doc.document_id, chunk.id


def run(ai, sid, turns, **kw):
    service, client = llm(ai, turns)
    run_id = create_run(READER, goal="g", research_session_id=sid)
    from agents.reader import _inputs

    inputs = _inputs(sid, kw.get("max_proposals", 6))
    return execute_run(READER, run_id, llm=service, **inputs), client


def test_reader_searches_reads_proposes_and_approval_records_evidence(ai, session_with_doc):
    sid, doc_id, chunk_id = session_with_doc
    result, client = run(ai, sid, [
        [call("search_passages", {"query": "August monsoon", "document_id": None})],
        [call("read_passage", {"passage_id": chunk_id})],
        [call("propose_evidence", {"passage_id": chunk_id, "quote": QUOTE, "reason": "Gives the sailing month."})],
        [FINISH],
    ])
    assert result.status == "completed"
    first_input = client.requests[0]["input_items"][0]["content"]
    assert f"document_id {doc_id}" in first_input and "port.pdf" in first_input

    [p] = proposal_service.list_proposals(research_session_id=sid)
    assert (p.kind, p.status) == ("evidence", "unreviewed")
    assert p.payload["excerpt"] == QUOTE and p.payload["locator_type"] == "page" and p.payload["locator_value"] == "2"
    assert evidence_service.session_evidence(sid) == [], "nothing is evidence until a person approves"

    approved = proposal_service.approve(p.id)
    [ev] = evidence_service.session_evidence(sid)
    assert approved.result_ref == f"evidence:{ev.id}"
    assert ev.excerpt == QUOTE and ev.locator_value == "2"
    assert "Agent-proposed (reader" in (ev.notes or "")


def test_reworded_quotes_are_refused_and_reported_to_the_agent(ai, session_with_doc):
    sid, _, chunk_id = session_with_doc
    result, client = run(ai, sid, [
        [call("search_passages", {"query": "August", "document_id": None})],
        [call("propose_evidence", {"passage_id": chunk_id, "quote": "Ships definitely left in August",
                                   "reason": "Date."})],
        [FINISH],
    ])
    assert result.status == "completed"
    refusal = client.requests[2]["input_items"][-1]["output"]
    assert "copied exactly" in refusal
    assert proposal_service.list_proposals(research_session_id=sid) == []


def test_reader_can_only_quote_passages_it_found(ai, session_with_doc, migrated_db):
    sid, _, chunk_id = session_with_doc
    result, client = run(ai, sid, [
        [call("propose_evidence", {"passage_id": chunk_id, "quote": QUOTE, "reason": "Date."})],
        [call("read_passage", {"passage_id": chunk_id})],
        [FINISH],
    ])
    outputs = [i["output"] for i in client.requests[-1]["input_items"] if i.get("type") == "function_call_output"]
    assert any("Only quote passages found" in o for o in outputs)
    assert any("Only read passages returned" in o for o in outputs)
    assert proposal_service.list_proposals(research_session_id=sid) == []


def test_passages_from_other_sessions_are_out_of_reach(ai, session_with_doc):
    sid, _, chunk_id = session_with_doc
    other = research_service.create_session(ResearchInput(title="Other", research_question="Unrelated question here?"))
    with pytest.raises(NotFoundError):
        docs.session_passage(other, chunk_id)
    assert docs.search_session_passages(other, "August") == []
    with pytest.raises(NotFoundError):
        proposal_service.propose_evidence(create_run(READER, goal="g", research_session_id=other), other,
                                          chunk_id, QUOTE, "Date.")


def test_search_misses_get_a_hint_and_limits_are_enforced(ai, session_with_doc, monkeypatch):
    from agents import reader

    monkeypatch.setattr(reader, "MAX_SEARCHES", 1)
    sid, _, _ = session_with_doc
    result, client = run(ai, sid, [
        [call("search_passages", {"query": "elephants", "document_id": None})],
        [call("search_passages", {"query": "August", "document_id": None})],
        [FINISH],
    ])
    outputs = [i["output"] for i in client.requests[-1]["input_items"] if i.get("type") == "function_call_output"]
    assert "Try other words" in outputs[0]
    assert "Search limit reached" in outputs[1]


def test_search_falls_back_to_passages_with_most_of_the_words(ai, session_with_doc):
    """A long document rarely has a passage with every word of a query: the closest ones still come back."""
    from services import document_service

    sid, _, _ = session_with_doc
    exact = document_service.search_session_passages(sid, "August monsoon")
    partial = document_service.search_session_passages(sid, "August elephants cyclones")
    assert exact and partial and partial[0].chunk_id == exact[0].chunk_id
    assert document_service.search_session_passages(sid, "elephants cyclones") == []


def test_reader_needs_documents_and_runs_in_the_background(ai, migrated_db, session_with_doc):
    empty = research_service.create_session(ResearchInput(title="Empty", research_question="Nothing uploaded yet?"))
    with pytest.raises(RuleViolation, match="no readable documents"):
        start_reader(empty)

    sid, _, chunk_id = session_with_doc
    service, _ = llm(ai, [[call("search_passages", {"query": "August", "document_id": None})],
                          [call("propose_evidence", {"passage_id": chunk_id, "quote": QUOTE, "reason": "Date."})],
                          [FINISH]])
    run_id = start_reader(sid, llm=service)
    for t in [t for t in threading.enumerate() if t.name == f"agent-run-{run_id}"]:
        t.join(timeout=10)
    view = get_run(run_id)
    assert view.status == "completed" and view.agent == "reader"
    assert len(proposal_service.list_proposals(run_id=run_id)) == 1


def test_duplicate_evidence_proposals_are_merged(ai, session_with_doc):
    sid, _, chunk_id = session_with_doc
    run_id = create_run(READER, goal="g", research_session_id=sid)
    a = proposal_service.propose_evidence(run_id, sid, chunk_id, QUOTE, "Date.")
    b = proposal_service.propose_evidence(run_id, sid, chunk_id, f"  {QUOTE.replace(' ', '  ')} ", "Same.")
    assert a.id == b.id
