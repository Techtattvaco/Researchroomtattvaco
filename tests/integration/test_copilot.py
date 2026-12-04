"""Research Copilot: retrieval, the grounding check on streamed answers, storage, permissions,
and the HTTP event stream. The model is a scripted fake that streams text in small chunks;
no network.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from config import load_settings
from core.access import acting_as
from core.database import session_scope
from core.exceptions import AIConfigurationError, AIRateLimitError
from core.models import AIUsageLog, CopilotMessage
from integrations.llm import LLMUsage, StreamEnd
from integrations.sources.openalex import normalize_work
from schemas.evidence import ClaimInput, EvidenceInput, LinkInput
from schemas.research import ResearchInput
from services import copilot_service, research_service, source_service
from services import evidence_service as ev_svc
from services.copilot_service import query_terms
from services.evidence_service import RuleViolation
from services.llm_service import LLMService
from services.research_service import NotFoundError
from tests.fixtures.openalex import work
from tests.integration.test_agents import make_user

# --- Fakes and fixtures ---------------------------------------------------------------------


class FakeStreamClient:
    """Streams scripted answers a few characters at a time. An answer may be an exception, or
    a (text, exception) pair: stream the text, then fail."""

    provider = "fake"

    def __init__(self, answers, chunk: int = 5):
        self.answers = list(answers)
        self.chunk = chunk
        self.requests: list[dict] = []

    def stream_text(self, **kwargs):
        self.requests.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text, failure = answer if isinstance(answer, tuple) else (answer, None)
        for i in range(0, len(text), self.chunk):
            yield text[i:i + self.chunk]
        if failure:
            raise failure
        yield StreamEnd("fake-model", "r1", LLMUsage(900, 100, 1000), 12)


@pytest.fixture
def ai(monkeypatch, migrated_db):
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    copilot_service._active.clear()
    return load_settings()


@pytest.fixture
def ctx(ai):
    sid = research_service.create_session(ResearchInput(title="Malabar pepper",
                                                        research_question="How did the monsoon shape the pepper trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id

    def evidence(excerpt, locator="42", notes=None):
        return ev_svc.add_evidence(EvidenceInput(source_id=src, research_session_id=sid, excerpt=excerpt,
                                                 locator_type="page", locator_value=locator, notes=notes))

    def claim(text, *evidence_ids):
        cid = ev_svc.create_claim(ClaimInput(research_session_id=sid, claim_text=text))
        for e in evidence_ids:
            ev_svc.link_evidence(LinkInput(claim_id=cid, evidence_id=e, relationship="supports"))
        return cid

    e1 = evidence("Pepper ships left Calicut with the late August monsoon winds.")
    e2 = evidence("Pepper prices in Lisbon doubled after the 1850 harvest failed.", locator="77")
    c1 = claim("The monsoon timetable fixed the pepper shipping season.", e1)
    return type("Ctx", (), dict(sid=sid, src=src, e1=e1, e2=e2, c1=c1, evidence=staticmethod(evidence),
                                claim=staticmethod(claim)))


def ask(ctx, message, answers, *, ai_settings=None, sid=None):
    client = FakeStreamClient(answers)
    prepared = copilot_service.begin(sid or ctx.sid, message)
    events = list(copilot_service.answer(prepared, LLMService(client, ai_settings or load_settings())))
    return events, client


def of(events, kind):
    return [d for k, d in events if k == kind]


# --- Answers ----------------------------------------------------------------------------------


def test_cited_answer_streams_sentences_and_is_stored(ctx):
    text = (f"Pepper ships sailed from Calicut with the late August monsoon [E{ctx.e1}].\n"
            f"An unverified claim says the monsoon fixed the shipping season [C{ctx.c1}].")
    events, client = ask(ctx, "When did pepper ships leave with the monsoon?", [text])

    assert [k for k, _ in events] == ["question", "retrieval", "sentence", "sentence", "done"]
    sentences = of(events, "sentence")
    assert [s["citations"] for s in sentences] == [[f"E{ctx.e1}"], [f"C{ctx.c1}"]]
    assert all(s["status"] == "cited" for s in sentences)

    stored = of(events, "done")[0]["message"]
    assert stored["role"] == "copilot" and stored["status"] == "completed" and stored["removed"] == 0
    # Only cited records are kept, plus the evidence behind a cited claim.
    assert set(stored["records"]) == {f"E{ctx.e1}", f"C{ctx.c1}"}
    assert stored["records"][f"E{ctx.e1}"]["locator"] == "page 42"
    assert f"[E{ctx.e1}]" in stored["content"]

    with session_scope() as s:
        rows = s.scalars(select(CopilotMessage).order_by(CopilotMessage.id)).all()
        assert [r.role for r in rows] == ["person", "copilot"]
        log = s.get(AIUsageLog, rows[1].ai_usage_log_id)
        assert log.operation == "copilot" and log.prompt_name == "copilot_answer" and log.total_tokens == 1000

    # The model saw labelled records and the session's question.
    sent = client.requests[0]["input_items"][0]["content"]
    assert f"[E{ctx.e1}] \"Pepper ships left Calicut" in sent and f"[C{ctx.c1}] Claim, status unsupported" in sent
    assert "How did the monsoon shape the pepper trade?" in sent


def test_uncited_and_invented_sentences_are_never_sent(ctx):
    text = (f"Ships left in late August [E{ctx.e1}]. Everyone in Kerala knew this. "
            "Prices tripled in 1851 [E999].\n")
    events, _ = ask(ctx, "When did the pepper ships leave?", [text])
    sentences = of(events, "sentence")
    assert [s["text"] for s in sentences] == ["Ships left in late August."]
    stored = of(events, "done")[0]["message"]
    assert stored["removed"] == 2
    with session_scope() as s:
        row = s.scalars(select(CopilotMessage).where(CopilotMessage.role == "copilot")).one()
        assert row.data["invented"] == ["E999"]
        assert "Everyone" not in row.content and "tripled" not in row.content


def test_answer_with_nothing_grounded_becomes_not_found(ctx):
    events, _ = ask(ctx, "What did the pepper traders eat?", ["They ate rice and fish, as everyone knows."])
    sentences = of(events, "sentence")
    assert len(sentences) == 1 and sentences[0]["status"] == "not_found"
    assert sentences[0]["text"].startswith("Not found in this session's evidence")


def test_model_not_found_sentence_is_kept(ctx):
    events, _ = ask(ctx, "Which ships returned to Calicut?",
                    ["Not found in this session's evidence: return voyages are not recorded."])
    assert of(events, "sentence")[0]["status"] == "not_found"


def test_not_found_prefix_cannot_carry_an_uncited_fact(ctx):
    """CR-02: the gap wording can't smuggle a fact past the citation check."""
    events, _ = ask(ctx, "When was the fort rebuilt?",
                    [f"Ships left in late August [E{ctx.e1}].\n"
                     "Not found in this session's evidence, but in 1857 the fort was rebuilt.\n"])
    texts = [s["text"] for s in of(events, "sentence")]
    assert texts == ["Ships left in late August."]
    assert of(events, "done")[0]["message"]["removed"] == 1


def test_no_matching_records_means_no_model_call(ctx):
    for i in range(copilot_service.MAX_EVIDENCE):  # a session too big to send whole
        ctx.evidence(f"Unrelated ledger entry number {i} about cotton.")
    events, client = ask(ctx, "Konkan boat-builders and steamships", [])
    assert client.requests == []
    sentence = of(events, "sentence")[0]
    assert sentence["status"] == "not_found" and "konkan" in sentence["text"].lower()


def test_empty_session_says_nothing_is_recorded(ai):
    sid = research_service.create_session(ResearchInput(title="Empty", research_question="Anything at all here?"))
    client = FakeStreamClient([])
    events = list(copilot_service.answer(copilot_service.begin(sid, "What do we know?"), LLMService(client, ai)))
    assert client.requests == []
    assert "nothing has been recorded" in of(events, "sentence")[0]["text"]


# --- Retrieval --------------------------------------------------------------------------------


def test_query_terms_drop_stopwords_and_stem():
    assert query_terms("What do we know about the pepper traders of Calicut in 1850?") == \
        ["pepper", "trad", "calicut", "1850"]


def test_large_session_sends_only_matching_records_ranked(ctx):
    for i in range(copilot_service.MAX_EVIDENCE + 5):
        ctx.evidence(f"Cotton bale tally {i} from the Surat warehouse.")
    found = copilot_service.retrieve(ctx.sid, "pepper monsoon Calicut")
    keys = list(found.records)
    assert keys[0] == f"E{ctx.e1}"  # matches three terms
    assert f"E{ctx.e2}" in keys and f"C{ctx.c1}" in keys
    assert not any("Cotton" in found.records[k].get("excerpt", "") for k in keys)
    assert not found.whole_session


def test_small_session_is_given_whole(ctx):
    found = copilot_service.retrieve(ctx.sid, "what do we have so far")
    assert found.whole_session and {f"E{ctx.e1}", f"E{ctx.e2}", f"C{ctx.c1}"} == set(found.records)


def test_evidence_behind_a_selected_claim_comes_along(ctx):
    for i in range(copilot_service.MAX_EVIDENCE + 2):
        ctx.evidence(f"Shipping season note {i} about timetables.")
    found = copilot_service.retrieve(ctx.sid, "timetable fixed season")
    assert f"C{ctx.c1}" in found.records and f"E{ctx.e1}" in found.records


def test_follow_up_uses_history_and_previous_terms(ctx):
    ask(ctx, "When did pepper ships leave Calicut?", [f"In late August [E{ctx.e1}]."])
    events, client = ask(ctx, "And prices?", [f"Prices doubled after 1850 [E{ctx.e2}]."])
    sent = client.requests[0]["input_items"][0]["content"]
    assert "Person: When did pepper ships leave Calicut?" in sent and "Copilot: In late August" in sent
    assert "pepper" in of(events, "retrieval")[0]["terms"]


# --- Rules ------------------------------------------------------------------------------------


def test_viewer_cannot_ask(ctx):
    viewer = make_user("viewer@example.test", "viewer")
    with acting_as(viewer), pytest.raises(Exception) as exc:
        copilot_service.begin(ctx.sid, "When did ships leave?")
    assert "role" in str(exc.value)


@pytest.mark.parametrize("message", ["", "  hi ", "x" * 1001])
def test_question_length_is_checked(ctx, message):
    with pytest.raises(RuleViolation):
        copilot_service.begin(ctx.sid, message)


def test_unknown_session(ctx):
    with pytest.raises(NotFoundError):
        copilot_service.begin(99999, "When did ships leave?")


def test_ai_not_configured_is_refused_before_starting(migrated_db):
    sid = research_service.create_session(ResearchInput(title="Test", research_question="A question here?"))
    with pytest.raises(AIConfigurationError):
        copilot_service.begin(sid, "When did ships leave?")


def test_one_answer_at_a_time_per_person(ctx):
    first = copilot_service.begin(ctx.sid, "When did ships leave?")
    with pytest.raises(RuleViolation, match="still answering"):
        copilot_service.begin(ctx.sid, "And prices?")
    list(copilot_service.answer(first, LLMService(FakeStreamClient([f"August [E{ctx.e1}]."]), load_settings())))
    copilot_service.begin(ctx.sid, "And prices?")  # released after the answer


def test_ai_failure_mid_answer_is_reported_and_stored_as_failed(ctx):
    events, _ = ask(ctx, "When did ships leave?",
                    [(f"Ships left in late August [E{ctx.e1}]. More text", AIRateLimitError("429"))])
    assert [s["text"] for s in of(events, "sentence")] == ["Ships left in late August."]
    error = of(events, "error")[0]
    assert "rate limit" in error["message"] and error["answer"]["status"] == "failed"
    with session_scope() as s:
        assert s.scalar(select(AIUsageLog.status).where(AIUsageLog.operation == "copilot")) == "failed"
    copilot_service.begin(ctx.sid, "Try again?")  # lock released


def test_conversations_are_private(ctx):
    ask(ctx, "When did ships leave?", [f"August [E{ctx.e1}]."])
    assert len(copilot_service.conversation(ctx.sid)) == 2
    other = make_user("other@example.test", "researcher")
    with acting_as(other):
        assert copilot_service.conversation(ctx.sid) == []


# --- Over HTTP --------------------------------------------------------------------------------


def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


@pytest.fixture
def http(monkeypatch, ctx):
    from fastapi.testclient import TestClient

    from api import auth
    from api.main import create_app
    from config import reset_settings_cache
    from tests.integration.test_api import SECRET, SUPABASE, add_user, bearer, token

    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.setenv("SUPABASE_URL", SUPABASE + "/")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    reset_settings_cache()
    auth.reset_jwks_cache()
    add_user("res@example.test", "researcher")
    add_user("viewer@example.test", "viewer")
    fake = FakeStreamClient([])
    real = LLMService
    monkeypatch.setattr(copilot_service, "LLMService", lambda: real(fake, load_settings()))
    return TestClient(create_app()), fake, (lambda email: bearer(token(email)))


def test_copilot_over_http(http, ctx):
    client, fake, auth_for = http
    fake.answers.append(f"Ships left in late August [E{ctx.e1}]. Uncited filler sentence.")
    h = auth_for("res@example.test")
    r = client.post(f"/api/v1/research/sessions/{ctx.sid}/copilot/messages",
                    json={"message": "When did ships leave?"}, headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = _events(r.text)
    assert [k for k, _ in events] == ["question", "retrieval", "sentence", "done"]
    assert "Uncited" not in r.text  # removed sentences never leave the server

    convo = client.get(f"/api/v1/research/sessions/{ctx.sid}/copilot", headers=h).json()
    assert convo["corpus"] == {"evidence": 2, "claims": 1}
    assert [m["role"] for m in convo["messages"]] == ["person", "copilot"]
    assert convo["messages"][1]["sentences"][0]["citations"] == [f"E{ctx.e1}"]
    assert convo["messages"][1]["removed"] == 1

    # Someone else sees an empty conversation.
    assert client.get(f"/api/v1/research/sessions/{ctx.sid}/copilot",
                      headers=auth_for("viewer@example.test")).json()["messages"] == []


def test_copilot_http_errors_before_streaming(http, ctx):
    client, _, auth_for = http
    url = f"/api/v1/research/sessions/{ctx.sid}/copilot/messages"
    assert client.post(url, json={"message": "When did ships leave?"},
                       headers=auth_for("viewer@example.test")).status_code == 403
    assert client.post("/api/v1/research/sessions/99999/copilot/messages", json={"message": "When?"},
                       headers=auth_for("res@example.test")).status_code == 404
    assert client.post(url, json={"message": "hi"}, headers=auth_for("res@example.test")).status_code == 422
    assert client.post(url, json={"message": "When did ships leave?"}).status_code == 401
