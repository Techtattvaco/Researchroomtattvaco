"""Durable background jobs: claiming, concurrency, scheduling, the acting person, recovery after
a restart, and agent runs rebuilt from the database. No network: models are scripted fakes."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from agents import jobs, runtime
from agents.scout import SCOUT, start_scout
from core.access import acting_as
from core.database import session_scope
from core.models import AgentRun, Job, User
from services import llm_service
from tests.integration.test_agents import FINISH, FakeToolClient, ai, call, catalogue, make_user, session_id  # noqa: F401

RAN: list[tuple[int, str]] = []


@jobs.handler("test:record")
def _record(ctx: jobs.JobContext) -> None:
    from core.access import current_actor

    if ctx.params.get("fail"):
        raise jobs.user_error("Nothing to do.")
    gate = ctx.params.get("gate")
    if gate:
        GATES[gate].wait(timeout=5)
    RAN.append((ctx.job_id, current_actor().role))


GATES: dict[str, threading.Event] = {}


@pytest.fixture(autouse=True)
def clean(migrated_db):
    RAN.clear()
    GATES.clear()
    yield


def status(job_id):
    return jobs.get_job(job_id).status


# --- Running ----------------------------------------------------------------------------------


def test_job_starts_at_once_and_runs_as_its_person():
    job_id = jobs.enqueue("test:record", params={})
    jobs.dispatcher().drain()
    assert status(job_id) == "succeeded" and RAN == [(job_id, "owner")]


def test_failure_is_recorded_with_a_safe_message():
    job_id = jobs.enqueue("test:record", params={"fail": True})
    jobs.dispatcher().drain()
    view = jobs.get_job(job_id)
    assert view.status == "failed" and view.error == "Nothing to do."


def test_concurrency_limit_queues_then_runs_the_rest():
    jobs.dispatcher().concurrency = 1
    GATES["a"] = threading.Event()
    first = jobs.enqueue("test:record", params={"gate": "a"})
    second = jobs.enqueue("test:record", params={})
    assert status(first) == "running" and status(second) == "queued"
    GATES["a"].set()
    jobs.dispatcher().drain()
    assert status(second) == "succeeded"  # picked up when the slot freed, without a poller


def test_scheduled_job_waits_for_its_time():
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    job_id = jobs.enqueue("test:record", params={}, run_after=later)
    jobs.dispatcher().drain()
    assert status(job_id) == "queued"
    with session_scope() as s:
        s.execute(update(Job).where(Job.id == job_id).values(run_after=datetime.now(timezone.utc)))
    jobs.dispatcher().poll_once()
    jobs.dispatcher().drain()
    assert status(job_id) == "succeeded"


def test_dedupe_key_gives_one_job():
    a = jobs.enqueue("test:record", params={}, dedupe_key="nightly:2026-12-02", start_now=False)
    b = jobs.enqueue("test:record", params={}, dedupe_key="nightly:2026-12-02", start_now=False)
    assert a == b
    with session_scope() as s:
        assert len(s.scalars(select(Job)).all()) == 1


def test_two_workers_never_claim_the_same_job():
    job_id = jobs.enqueue("test:record", params={}, start_now=False)
    other = jobs.Dispatcher()
    assert other._claim(job_id)  # the new lease token
    assert jobs.dispatcher()._claim(job_id) is None


def test_role_is_reread_and_deactivated_people_jobs_dont_run():
    person = make_user("res@example.test", "researcher")
    with acting_as(person):
        promoted = jobs.enqueue("test:record", params={}, start_now=False)
    with session_scope() as s:
        s.get(User, person.user_id).role = "editor"
    jobs.dispatcher().drain()
    assert RAN == [(promoted, "editor")]  # the role when it runs, not when it was queued

    with acting_as(person):
        blocked = jobs.enqueue("test:record", params={}, start_now=False)
    with session_scope() as s:
        s.get(User, person.user_id).is_active = False
    jobs.dispatcher().drain()
    assert jobs.get_job(blocked).error == "The person who started this no longer has access."
    assert len(RAN) == 1


# --- Recovery after a restart -----------------------------------------------------------------


def _orphan(job_id, *, run_status=None, seconds_ago=300):
    """Make a job look like a dead process was running it."""
    with session_scope() as s:
        job = s.get(Job, job_id)
        job.status, job.locked_by, job.attempts = "running", "dead-process", 1
        job.heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)
        if run_status:
            s.get(AgentRun, job.run_id).status = run_status


def test_run_cut_off_before_starting_is_queued_again(ai, session_id):
    run_id = runtime.create_run(SCOUT, goal="g", research_session_id=session_id)
    job_id = jobs.enqueue("test:record", params={}, run_id=run_id, start_now=False)
    _orphan(job_id, run_status="queued")
    assert jobs.dispatcher().recover_orphans() == 1
    assert status(job_id) == "queued"


def test_run_cut_off_part_way_is_failed_with_a_plain_message(ai, session_id):
    run_id = runtime.create_run(SCOUT, goal="g", research_session_id=session_id)
    job_id = jobs.enqueue("test:record", params={}, run_id=run_id, start_now=False)
    _orphan(job_id, run_status="running")
    jobs.dispatcher().recover_orphans()
    assert status(job_id) == "failed"
    run = runtime.get_run(run_id)
    assert run.status == "failed" and run.error == jobs.CUT_OFF_MESSAGE
    assert run.steps[-1].kind == "error"


def test_a_live_heartbeat_is_left_alone(ai, session_id):
    job_id = jobs.enqueue("test:record", params={}, start_now=False)
    _orphan(job_id, seconds_ago=10)  # another process, still heartbeating
    assert jobs.dispatcher().recover_orphans() == 0
    assert status(job_id) == "running"


def test_heartbeat_refreshes_running_jobs():
    GATES["h"] = threading.Event()
    job_id = jobs.enqueue("test:record", params={"gate": "h"})
    with session_scope() as s:
        s.execute(update(Job).where(Job.id == job_id).values(heartbeat_at=datetime(2000, 1, 1, tzinfo=timezone.utc)))
    jobs.dispatcher().heartbeat()
    with session_scope() as s:
        assert s.get(Job, job_id).heartbeat_at.year > 2000
    GATES["h"].set()


# --- Agent runs are rebuilt from the database -------------------------------------------------


def test_queued_scout_run_survives_a_restart(ai, catalogue, session_id, monkeypatch):
    client = FakeToolClient([[call("search_sources", {"query": "monsoon"})],
                             [call("propose_source", {"source_id": "W1", "reason": "Core."})], [FINISH]])
    monkeypatch.setattr(llm_service, "build_default_client", lambda settings=None: client)
    jobs.dispatcher().concurrency = 0  # busy: the run stays queued
    run_id = start_scout(session_id)
    assert runtime.get_run(run_id).status == "queued"

    jobs.reset_dispatcher()  # "restart": in-memory state is gone; only the database remains
    jobs.dispatcher().poll_once()
    jobs.dispatcher().drain()
    run = runtime.get_run(run_id)
    assert run.status == "completed" and [s.tool_name for s in run.steps if s.kind == "tool_call"] == \
        ["search_sources", "propose_source"]


def test_background_inputs_must_be_plain_json(ai, session_id):
    run_id = runtime.create_run(SCOUT, goal="g", research_session_id=session_id)
    with pytest.raises(TypeError, match="plain JSON"):
        runtime.execute_in_background(SCOUT, run_id, variables={}, scratch={"seen": {"a", "b"}})


def test_agents_are_found_by_name():
    assert runtime.agent_named("scout") is SCOUT
