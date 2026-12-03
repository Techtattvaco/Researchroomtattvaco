"""Search by meaning, indexing, the Copilot's use of it, the embedding client, and AI usage and
quality reporting (AI-native Phase 6). A deterministic fake embedder groups related words into
shared "concepts", so paraphrases land close together; no network."""

from __future__ import annotations

import hashlib
import math
import re

import pytest
import requests
from sqlalchemy import select

from agents import indexing, jobs
from core.access import PermissionDeniedError, acting_as
from core.database import session_scope
from core.models import AIUsageLog, Claim, Embedding
from integrations.embeddings import DIMENSIONS, EmbeddingError, SupabaseEmbeddingClient
from integrations.sources.openalex import normalize_work
from schemas.evidence import ClaimInput, EvidenceInput
from schemas.research import ResearchInput
from services import copilot_service, embedding_service, evidence_service, research_service, source_service, usage_service
from services.library_search_service import SearchFilters, search_combined
from tests.fixtures.openalex import work
from tests.integration.test_agents import make_user

CONCEPTS = [
    {"ship", "ships", "vessel", "vessels", "sail", "sailed", "voyage", "voyages", "departure", "departures", "left"},
    {"paid", "pay", "wages", "wage", "silver", "compensated", "salary"},
    {"storm", "storms", "cyclone", "cyclones", "lost", "sinking", "wreck"},
    {"price", "prices", "cost", "expensive", "market"},
    {"monsoon", "winds", "wind", "season"},
]


class FakeEmbedder:
    model = "fake-concepts"

    def __init__(self, fail: bool = False):
        self.calls, self.fail = 0, fail

    def embed(self, texts):
        self.calls += 1
        if self.fail:
            raise EmbeddingError("The embedding service could not be reached.")
        return [self._vector(t) for t in texts]

    @staticmethod
    def _vector(text):
        v = [0.0] * DIMENSIONS
        for word in re.findall(r"[a-z]+", text.lower()):
            hits = [i for i, group in enumerate(CONCEPTS) if word in group]
            for i in hits:
                v[i] += 1.0
            if not hits:  # unrelated words spread thinly, so they barely matter
                v[50 + int(hashlib.md5(word.encode()).hexdigest(), 16) % (DIMENSIONS - 50)] += 0.15
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]


@pytest.fixture
def embedder(migrated_db):
    fake = FakeEmbedder()
    embedding_service.set_client(fake)
    yield fake
    embedding_service.set_client(None)


@pytest.fixture
def session(migrated_db):
    sid = research_service.create_session(ResearchInput(title="Pepper", research_question="How did monsoons shape trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id

    def evidence(text, sid_=sid, src_=src):
        return evidence_service.add_evidence(EvidenceInput(source_id=src_, research_session_id=sid_, excerpt=text,
                                                           locator_type="page", locator_value="1"))

    return type("S", (), dict(sid=sid, src=src, evidence=staticmethod(evidence)))


# --- Indexing ------------------------------------------------------------------------------------


def test_index_embeds_new_records_once_and_only_changes_after(embedder, session):
    e1 = session.evidence("Crews were paid in silver on their return to port.")
    cid = evidence_service.create_claim(ClaimInput(research_session_id=session.sid, claim_text="Sailors received silver."))
    first = embedding_service.index_pending()
    assert first.embedded >= 3 and first.error is None  # evidence, claim, source
    assert embedding_service.index_pending().embedded == 0  # nothing changed
    assert not embedding_service.needs_indexing()
    with session_scope() as s:
        s.get(Claim, cid).claim_text = "Sailors were compensated in silver coins."
    assert embedding_service.needs_indexing()
    assert embedding_service.index_pending().embedded == 1
    with session_scope() as s:
        assert s.scalar(select(Embedding).where(Embedding.kind == "evidence", Embedding.ref_id == e1)) is not None


def test_vectors_of_deleted_records_are_removed(embedder, session):
    cid = evidence_service.create_claim(ClaimInput(research_session_id=session.sid, claim_text="A claim to delete later."))
    embedding_service.index_pending()
    with session_scope() as s:
        s.delete(s.get(Claim, cid))
    assert embedding_service.index_pending().removed == 1


def test_index_failure_is_reported_not_raised(session):
    embedding_service.set_client(FakeEmbedder(fail=True))
    try:
        session.evidence("Ships left with the August monsoon winds.")
        result = embedding_service.index_pending()
        assert result.embedded == 0 and "could not be reached" in result.error
    finally:
        embedding_service.set_client(None)


# --- Searching -------------------------------------------------------------------------------------


def test_finds_records_by_meaning_without_shared_words(embedder, session):
    pay = session.evidence("Crews were paid in silver on their return to port.")
    session.evidence("Lisbon pepper prices doubled after the harvest failed.")
    embedding_service.index_pending()
    matches = embedding_service.nearest("sailor wages", ("evidence",))
    assert matches and matches[0].ref_id == pay


def test_session_filter_and_minimum_similarity(embedder, session):
    other = research_service.create_session(ResearchInput(title="Other", research_question="Something unrelated here?"))
    src2 = source_service.register_candidate(other, normalize_work(work(2)), "q").source_id
    mine = session.evidence("Vessels were lost to cyclones off the coast.")
    theirs = session.evidence("Storms sank many ships near the harbour.", sid_=other, src_=src2)
    embedding_service.index_pending()
    found = {m.ref_id for m in embedding_service.nearest("storms wreck ships", ("evidence",),
                                                         research_session_id=session.sid)}
    assert mine in found and theirs not in found
    assert embedding_service.nearest("completely unrelated archive cataloguing", ("evidence",)) == []


def test_search_is_off_or_failing_means_keyword_only(session):
    session.evidence("Crews were paid in silver on their return to port.")
    assert embedding_service.nearest("sailor wages") == []  # not configured
    r = search_combined("silver", SearchFilters(kinds=("evidence",)))
    assert not r.meaning_enabled and [h.match for h in r.hits] == ["words"]
    embedding_service.set_client(FakeEmbedder(fail=True))
    try:
        assert embedding_service.nearest("sailor wages") == []
    finally:
        embedding_service.set_client(None)


def test_combined_search_marks_words_meaning_and_both(embedder, session):
    words = session.evidence("Silver coins were minted in Goa.")
    both = session.evidence("Crews were paid in silver on their return.")
    meaning = session.evidence("Sailors got their wages and salary.")
    embedding_service.index_pending()
    r = search_combined("paid silver", SearchFilters(kinds=("evidence",)))
    got = {h.hit.id: h.match for h in r.hits}
    # Keyword search needs every word: only "both" has "paid" and "silver"; meaning adds the rest.
    assert r.meaning_enabled and got[both] == "both" and got[meaning] == "meaning"
    assert got.get(words) != "both"
    assert [h.match for h in r.hits][0] == "both"  # keyword matches come first


# --- The Copilot uses it for large sessions --------------------------------------------------------


def test_copilot_adds_evidence_found_by_meaning(embedder, session, monkeypatch):
    for i in range(copilot_service.MAX_EVIDENCE + 3):
        session.evidence(f"Ledger entry {i} listing bales of cotton and indigo.")
    pay = session.evidence("Crews were paid in silver on their return to port.")
    embedding_service.index_pending()
    found = copilot_service.retrieve(session.sid, "How were sailors compensated?")
    assert f"E{pay}" in found.records and found.by_meaning >= 1
    assert "found by meaning" in copilot_service._search_note(found)


# --- Background indexing ---------------------------------------------------------------------------


def test_worker_queues_indexing_only_when_needed(embedder, session):
    make_user("boss@example.test", "owner")
    session.evidence("Ships left with the August monsoon winds.")
    job_id = indexing.queue_indexing_if_needed()
    assert job_id is not None
    jobs.dispatcher().drain()
    assert jobs.get_job(job_id).status == "succeeded"
    assert indexing.queue_indexing_if_needed() is None  # up to date


# --- The embedding client ----------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class FakeHTTP:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, json, timeout, headers):
        self.calls.append((json["inputs"], headers))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok(n):
    return FakeResponse(200, {"embeddings": [[0.1] * DIMENSIONS for _ in range(n)], "model": "gte-small"})


def test_client_batches_and_sends_the_secret(monkeypatch):
    monkeypatch.setattr("integrations.embeddings.time.sleep", lambda s: None)
    http = FakeHTTP([ok(8), ok(2)])
    vectors = SupabaseEmbeddingClient("https://x/functions/v1/embed", "s3cret", session=http).embed([f"t{i}" for i in range(10)])
    assert len(vectors) == 10 and [len(c[0]) for c in http.calls] == [8, 2]
    assert http.calls[0][1] == {"x-embed-secret": "s3cret"}


def test_client_retries_cold_starts_and_reports_clear_errors(monkeypatch):
    monkeypatch.setattr("integrations.embeddings.time.sleep", lambda s: None)
    http = FakeHTTP([FakeResponse(503), requests.ConnectionError(), ok(1)])
    assert len(SupabaseEmbeddingClient("u", "s", session=http).embed(["a"])) == 1
    with pytest.raises(EmbeddingError, match="refused the secret"):
        SupabaseEmbeddingClient("u", "wrong", session=FakeHTTP([FakeResponse(403)])).embed(["a"])
    with pytest.raises(EmbeddingError, match="unexpected response"):
        SupabaseEmbeddingClient("u", "s", session=FakeHTTP([FakeResponse(200, {"embeddings": [[0.1]]})])).embed(["a"])


# --- Usage and quality reporting -----------------------------------------------------------------------


def _log(operation, status="succeeded", tokens=(100, 20), cost=None):
    with session_scope() as s:
        s.add(AIUsageLog(operation=operation, provider="groq", model="m", prompt_name="p", prompt_version=1,
                         prompt_hash="h", status=status, input_tokens=tokens[0], output_tokens=tokens[1],
                         total_tokens=sum(tokens), cost_usd=cost))


def test_usage_by_day_and_operation(migrated_db):
    _log("copilot")
    _log("copilot", status="failed", tokens=(0, 0))
    _log("agent:scout", tokens=(1000, 200), cost=0.001)
    days = usage_service.daily(7)
    assert len(days) == 7 and days[-1].calls == 3 and days[-1].failures == 1 and days[0].calls == 0
    ops = usage_service.by_operation(7)
    assert [o.key for o in ops] == ["agent:scout", "copilot"] and ops[0].cost_usd == 0.001 and ops[1].cost_usd is None


def test_usage_and_evals_are_admin_only(migrated_db):
    researcher = make_user("res@example.test", "researcher")
    with acting_as(researcher):
        with pytest.raises(PermissionDeniedError):
            usage_service.daily()
        with pytest.raises(PermissionDeniedError):
            usage_service.eval_runs()


def test_eval_runs_are_recorded_and_listed_with_failures(migrated_db):
    usage_service.record_eval_run(suite="copilot", model="m", prompts={"copilot_answer": 1}, cases=2, passed=1,
                                  input_tokens=10, output_tokens=5, cost_usd=None, git_commit="abc",
                                  details={"cases": [{"id": "a", "passed": True}, {"id": "b", "passed": False}]})
    [run] = usage_service.eval_runs()
    assert (run.suite, run.passed, run.cases) == ("copilot", 1, 2) and [f["id"] for f in run.failures] == ["b"]


def test_insights_over_http(embedder, session):
    from fastapi.testclient import TestClient

    from api.main import create_app

    session.evidence("Crews were paid in silver on their return to port.")
    embedding_service.index_pending()
    client = TestClient(create_app())
    r = client.get("/api/v1/library/search", params={"q": "sailor wages", "kinds": "evidence"}).json()
    assert r["meaning_enabled"] and r["hits"][0]["match"] == "meaning"
    usage = client.get("/api/v1/admin/usage", params={"days": 7}).json()
    assert len(usage["daily"]) == 7 and usage["pricing_configured"] is False
    status = client.get("/api/v1/admin/search-index").json()
    assert status["enabled"] and status["indexed"]["evidence"] == 1
    assert client.post("/api/v1/admin/search-index/run").json()["queued"] is True
