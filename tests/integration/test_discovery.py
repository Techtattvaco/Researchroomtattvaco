"""Nightly Discovery: the agent's grounding rules, the feed, editorial decisions, the account it
runs as, and the nightly trigger over HTTP. Scripted model and fake catalogue; no network."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from agents import discovery, jobs, runtime
from config import reset_settings_cache
from core.access import PermissionDeniedError, acting_as
from core.database import session_scope
from core.models import DiscoveryItem, SessionSource, Source
from integrations.sources.base import SearchResponse
from schemas.research import ResearchInput
from services import discovery_service, llm_service, research_service, source_service
from services.evidence_service import RuleViolation
from tests.integration.test_agents import FakeToolClient, ai, call, candidate, make_user  # noqa: F401

TODAY = date(2026, 12, 2)
REPORT = call("finish", {"summary": "Searched recent work.", "queries_tried": ["monsoon trade"], "gaps": []})


class RecentCatalogue:
    key, name, capabilities = "openalex", "Fake", frozenset({"search"})

    def __init__(self):
        self.calls = []
        self.results = [candidate(1), candidate(2), candidate(3, is_retracted=True), candidate(4)]

    def search(self, query, limit=10, published_since=None):
        self.calls.append((query, published_since))
        return SearchResponse(query=query, results=tuple(self.results[:limit]), total_count=len(self.results))


@pytest.fixture
def world(ai, monkeypatch):
    owner = make_user("boss@example.test", "owner")
    catalogue = RecentCatalogue()
    monkeypatch.setattr(source_service, "get_provider", lambda key="openalex": catalogue)
    sid = research_service.create_session(ResearchInput(title="Monsoon trade",
                                                        research_question="How did monsoons shape trade?"))
    return type("World", (), dict(owner=owner, catalogue=catalogue, sid=sid))


def model(monkeypatch, turns):
    client = FakeToolClient(turns)
    monkeypatch.setattr(llm_service, "build_default_client", lambda settings=None: client)
    return client


def tool_results(run_id):
    return [s.data["result"] for s in runtime.get_run(run_id).steps if s.kind == "tool_call"]


def nightly(monkeypatch, turns, today=TODAY):
    client = model(monkeypatch, turns)
    job_id, queued = discovery.schedule_nightly(today)
    jobs.dispatcher().drain()
    return jobs.get_job(job_id), queued, client


# --- The nightly run ---------------------------------------------------------------------------


def test_nightly_run_fills_the_feed_with_unreviewed_candidates(world, monkeypatch):
    job, queued, client = nightly(monkeypatch, [
        [call("search_recent", {"query": "monsoon trade"})],
        [call("propose_source", {"source_id": "W1", "session_id": world.sid, "reason": "New study of the trade."}),
         call("propose_subject", {"title": "The Pepper Winds", "logline": "How sailors read the monsoon to cross "
                                  "the Arabian Sea.", "source_ids": ["W1", "W2"], "reason": "Strong characters."})],
        [REPORT]])
    assert queued and job.status == "succeeded"
    run = runtime.get_run(job.run_id)
    assert run.status == "completed" and run.agent == "discovery" and run.created_by == world.owner.user_id
    assert world.catalogue.calls == [("monsoon trade", TODAY - timedelta(days=discovery.SINCE_DAYS))]

    items = discovery_service.feed()
    assert {(i.kind, i.status) for i in items} == {("source", "candidate"), ("subject", "candidate")}
    source = next(i for i in items if i.kind == "source")
    assert source.research_session_id == world.sid and source.works[0]["external_id"] == "W1"
    subject = next(i for i in items if i.kind == "subject")
    assert [w["external_id"] for w in subject.works] == ["W1", "W2"]
    # The model saw the active session and the date window.
    first = client.requests[0]["input_items"][0]["content"]
    assert f"session_id {world.sid}: Monsoon trade" in first and f"since {(TODAY - timedelta(days=discovery.SINCE_DAYS)).isoformat()}" in first


def test_nightly_trigger_is_once_per_date(world, monkeypatch):
    job, _, _ = nightly(monkeypatch, [[REPORT]])
    again, queued = discovery.schedule_nightly(TODAY)
    assert again == job.id and not queued
    assert len(runtime.list_runs()) >= 1
    with acting_as(world.owner):
        assert len([r for r in runtime.list_runs() if r.agent == "discovery"]) == 1


def test_grounding_rules_are_enforced(world, monkeypatch):
    job, _, _ = nightly(monkeypatch, [
        [call("propose_source", {"source_id": "W1", "session_id": world.sid, "reason": "Before searching."})],
        [call("search_recent", {"query": "monsoon"})],
        [call("propose_source", {"source_id": "W3", "session_id": world.sid, "reason": "Retracted."}),
         call("propose_source", {"source_id": "W1", "session_id": 99999, "reason": "Unlisted session."}),
         call("propose_subject", {"title": "One source only", "logline": "A thin idea with a single work behind it.",
                                  "source_ids": ["W1"], "reason": "Thin."}),
         call("propose_subject", {"title": "Invented", "logline": "Backed by a work nobody found tonight.",
                                  "source_ids": ["W1", "W77"], "reason": "Made up."})],
        [REPORT]])
    results = " ".join(tool_results(job.run_id))
    assert "Only use ids returned by search_recent" in results
    assert "retracted" in results and "not one of the active sessions" in results
    assert "needs 2-5 supporting results" in results and "W77" in results
    assert discovery_service.feed() == []


def test_works_already_known_are_flagged_and_refused(world, monkeypatch):
    nightly(monkeypatch, [[call("search_recent", {"query": "monsoon"})],
                          [call("propose_source", {"source_id": "W1", "session_id": world.sid, "reason": "Good."})],
                          [REPORT]], today=TODAY)
    job, _, _ = nightly(monkeypatch, [[call("search_recent", {"query": "monsoon"})],
                                      [call("propose_source", {"source_id": "W1", "session_id": world.sid,
                                                               "reason": "Again."})], [REPORT]],
                        today=TODAY + timedelta(days=1))
    results = tool_results(job.run_id)
    assert '"already_known": true' in results[0] and "already known" in results[1]
    assert len(discovery_service.feed()) == 1


def test_limits_on_searches_and_candidates(world, monkeypatch):
    searches = [call("search_recent", {"query": f"theme {i}"}, cid=f"s{i}") for i in range(discovery.MAX_SEARCHES + 1)]
    job, _, _ = nightly(monkeypatch, [searches, [REPORT]])
    assert "Search limit reached" in tool_results(job.run_id)[-1]


def test_no_active_sessions_means_no_model_call(ai, monkeypatch):
    make_user("boss@example.test", "owner")
    job, _, client = nightly(monkeypatch, [])
    run = runtime.get_run(job.run_id)
    assert client.requests == [] and run.status == "completed" and "nothing to search" in run.summary


def test_discovery_account_must_be_an_editor(world, monkeypatch):
    make_user("res@example.test", "researcher")
    monkeypatch.setenv("DISCOVERY_RUN_AS", "res@example.test")
    reset_settings_cache()
    with pytest.raises(Exception, match="must be an active editor"):
        discovery.schedule_nightly(TODAY)
    monkeypatch.setenv("DISCOVERY_RUN_AS", "boss@example.test")
    reset_settings_cache()
    assert discovery.discovery_account().email == "boss@example.test"


# --- Editorial decisions -----------------------------------------------------------------------


def _source_candidate(world, monkeypatch):
    nightly(monkeypatch, [[call("search_recent", {"query": "monsoon"})],
                          [call("propose_source", {"source_id": "W1", "session_id": world.sid, "reason": "Good."})],
                          [REPORT]])
    return discovery_service.feed()[0]


def test_approving_a_source_registers_it_to_the_session(world, monkeypatch):
    item = _source_candidate(world, monkeypatch)
    done = discovery_service.approve(item.id, research_session_id=world.sid, note="Useful")
    assert done.status == "approved" and done.result_ref.startswith("source:")
    with session_scope() as s:
        src = s.get(Source, int(done.result_ref.split(":")[1]))
        assert src.title == "Work 1" and "Discovery" in src.provenance_notes
        assert s.scalar(select(SessionSource).where(SessionSource.research_session_id == world.sid)) is not None
    with pytest.raises(RuleViolation, match="already approved"):
        discovery_service.reject(item.id)


def test_researchers_cannot_decide_but_can_read(world, monkeypatch):
    item = _source_candidate(world, monkeypatch)
    researcher = make_user("res@example.test", "researcher")
    with acting_as(researcher):
        assert len(discovery_service.feed()) == 1
        with pytest.raises(PermissionDeniedError):
            discovery_service.approve(item.id)
        with pytest.raises(PermissionDeniedError):
            discovery.start_now()


def test_rejecting_keeps_the_candidate_and_note(world, monkeypatch):
    item = _source_candidate(world, monkeypatch)
    discovery_service.reject(item.id, note="Off topic")
    with session_scope() as s:
        row = s.get(DiscoveryItem, item.id)
        assert row.status == "rejected" and row.review_note == "Off topic"
    assert discovery_service.feed() == [] and len(discovery_service.feed(status="rejected")) == 1


def test_run_now_is_one_at_a_time(world, monkeypatch):
    model(monkeypatch, [[REPORT]])
    jobs.dispatcher().concurrency = 0  # keep it queued
    discovery.start_now()
    with pytest.raises(RuleViolation, match="already running"):
        discovery.start_now()


# --- The nightly trigger over HTTP --------------------------------------------------------------


def test_nightly_trigger_needs_its_secret(world, monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import create_app

    model(monkeypatch, [[REPORT]])
    url = "/api/v1/schedules/discovery"
    assert TestClient(create_app()).post(url).status_code == 503  # CRON_SECRET not set: refused
    monkeypatch.setenv("CRON_SECRET", "s3cret-value")
    reset_settings_cache()
    client = TestClient(create_app())
    assert client.post(url, headers={"X-Cron-Secret": "wrong"}).status_code == 403
    first = client.post(url, headers={"X-Cron-Secret": "s3cret-value"})
    assert first.status_code == 202 and first.json()["queued"] is True
    second = client.post(url, headers={"X-Cron-Secret": "s3cret-value"})
    assert second.status_code == 200 and second.json() == {**first.json(), "queued": False}


def test_feed_over_http(world, monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import create_app

    _source_candidate(world, monkeypatch)
    body = TestClient(create_app()).get("/api/v1/discovery").json()
    assert len(body["items"]) == 1 and body["counts"] == {"candidate": 1}
    assert body["last_run"]["status"] == "completed"
