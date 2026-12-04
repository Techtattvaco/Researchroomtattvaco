"""Job leases and fencing (P0 T7, SR-14; PRODUCT_AUDIT.md §C2.3, acceptance criteria 2 and 7).

The first group runs on any database. The lease-loss group (AC 7) needs real row locks and
transaction time limits, so it runs on PostgreSQL only (the CI PostgreSQL job, or locally with
RR_TEST_POSTGRES_URL).
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError

from agents import jobs, runtime
from agents.scout import SCOUT
from core.access import acting_as
from core.database import session_scope
from core.models import AgentRun, AgentStep, AuditLog, Job, JobAttempt
from repositories import audit_repository as audit
from services import llm_service
from tests.integration.test_agents import FINISH, FakeToolClient, ai, call, catalogue, session_id  # noqa: F401

postgres_only = pytest.mark.skipif(not os.environ.get("RR_TEST_POSTGRES_URL"),
                                   reason="needs PostgreSQL row locks (RR_TEST_POSTGRES_URL)")


@pytest.fixture(autouse=True)
def clean(migrated_db):
    yield


@jobs.handler("test:noop")
def _noop(ctx: jobs.JobContext) -> None:
    pass


def _claimed(worker: jobs.Dispatcher | None = None) -> tuple[int, str, jobs.Dispatcher]:
    worker = worker or jobs.Dispatcher()
    job_id = jobs.enqueue("test:noop", params={}, start_now=False)
    token = worker._claim(job_id)
    assert token
    return job_id, token, worker


def _set_lease(job_id: int, *, expires_in: float) -> None:
    with session_scope() as s:
        s.execute(update(Job).where(Job.id == job_id)
                  .values(lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in)))


def _audit_count(action: str) -> int:
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == action))


def _attempts(job_id: int) -> list[tuple[int, str]]:
    with session_scope() as s:
        return [(a.attempt, a.outcome) for a in
                s.scalars(select(JobAttempt).where(JobAttempt.job_id == job_id).order_by(JobAttempt.attempt))]


# --- Any database ------------------------------------------------------------------------------


def test_a_claim_gets_a_fresh_lease_and_an_attempt_record():
    job_id, token, _ = _claimed()
    with session_scope() as s:
        job = s.get(Job, job_id)
        assert job.lease_token == token and job.status == "running"
        assert jobs._aware(job.lease_expires_at) > datetime.now(timezone.utc) + timedelta(seconds=60)
    assert _attempts(job_id) == [(1, "running")]


def test_finish_closes_the_lease_and_the_attempt():
    job_id = jobs.enqueue("test:noop", params={})
    jobs.dispatcher().drain()
    with session_scope() as s:
        job = s.get(Job, job_id)
        assert (job.status, job.lease_token, job.lease_expires_at) == ("succeeded", None, None)
    assert _attempts(job_id) == [(1, "succeeded")]


def test_a_stale_worker_cannot_change_the_job_after_recovery():
    """AC 2: once recovery has taken an expired job, the old worker's finish writes nothing."""
    job_id, token, stale = _claimed()
    _set_lease(job_id, expires_in=-1)
    assert jobs.Dispatcher().recover_orphans() == 1
    before = jobs.get_job(job_id)
    stale._finish(job_id, token, jobs.JobStatus.SUCCEEDED)
    after = jobs.get_job(job_id)
    assert (after.status, after.error, after.finished_at) == (before.status, before.error, before.finished_at)
    assert after.status in ("queued", "failed")
    assert _attempts(job_id) == [(1, "cut_off")], "the stale worker didn't overwrite the outcome"


def test_a_fenced_transaction_needs_the_lease_with_margin_to_spare():
    job_id, token, _ = _claimed()
    _set_lease(job_id, expires_in=10)  # less than FENCE_MARGIN left
    with pytest.raises(jobs.LeaseLost):
        with jobs.fenced_session(job_id, token) as s:
            audit.record(s, "test.fenced", "job", job_id)
    with pytest.raises(jobs.LeaseLost):
        with jobs.fenced_session(job_id, "someone-elses-token") as s:
            audit.record(s, "test.fenced", "job", job_id)
    assert _audit_count("test.fenced") == 0
    _set_lease(job_id, expires_in=60)
    with jobs.fenced_session(job_id, token) as s:
        audit.record(s, "test.fenced", "job", job_id)
    assert _audit_count("test.fenced") == 1


def test_heartbeat_renews_its_own_lease_and_notices_a_lost_one():
    worker = jobs.Dispatcher()
    job_id, token, _ = _claimed(worker)
    worker._leases[job_id] = token
    _set_lease(job_id, expires_in=20)
    worker.heartbeat()
    with session_scope() as s:
        assert jobs._aware(s.get(Job, job_id).lease_expires_at) > datetime.now(timezone.utc) + timedelta(seconds=60)
    with session_scope() as s:
        s.get(Job, job_id).lease_token = "taken-by-recovery"
    worker.heartbeat()
    assert job_id in worker._lost


def test_ensure_lease_stops_early_when_little_lease_is_left():
    job_id, token, _ = _claimed()
    ctx = jobs._current_lease.set(jobs._Lease(job_id, token))
    try:
        jobs.ensure_lease()
        _set_lease(job_id, expires_in=20)  # renewals have been failing
        with pytest.raises(jobs.LeaseLost):
            jobs.ensure_lease()
    finally:
        jobs._current_lease.reset(ctx)


def test_an_agent_run_that_loses_its_lease_stops_without_writing(ai, catalogue, session_id, monkeypatch):
    """The runtime's own writes are fenced: after the lease is taken, the stale worker adds no
    timeline step and doesn't mark the run finished or failed."""
    client = FakeToolClient([[call("search_sources", {"query": "monsoon"})],
                             [call("propose_source", {"source_id": "W1", "reason": "Core."})], [FINISH]])
    monkeypatch.setattr(llm_service, "build_default_client", lambda settings=None: client)
    real = runtime._stop_requested
    seen = {"n": 0}

    def steal_after_first_turn(run_id):
        seen["n"] += 1
        if seen["n"] == 2:  # after the first model call and tool call were recorded
            with session_scope() as s:
                s.execute(update(Job).where(Job.run_id == run_id).values(lease_token="taken-by-recovery"))
        return real(run_id)

    monkeypatch.setattr(runtime, "_stop_requested", steal_after_first_turn)
    from agents.scout import start_scout
    run_id = start_scout(session_id)
    jobs.dispatcher().drain()

    with session_scope() as s:
        run = s.get(AgentRun, run_id)
        job = s.scalars(select(Job).where(Job.run_id == run_id)).one()
        kinds = [st.kind for st in s.scalars(select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.seq))]
        assert run.status == "running", "the stale worker didn't mark the run finished or failed"
        assert job.status == "running" and job.lease_token == "taken-by-recovery"
        assert "finish" not in kinds and "error" not in kinds
        assert kinds.count("model_call") == 1, "no model call was recorded after the lease was lost"
    assert _attempts(job.id) == [(1, "lost")]


# --- PostgreSQL: lease loss around a transaction (AC 7) --------------------------------------


def _in_thread(fn):
    out: dict = {}

    def target():
        try:
            with acting_as(None):
                out["value"] = fn()
        except Exception as exc:  # reported to the test
            out["error"] = exc

    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, out


@postgres_only
def test_7a_7e_recovery_and_renewal_wait_for_an_open_fenced_transaction():
    """(a) A pauses mid-transaction while the lease clock passes expiry: B's recovery waits on
    the row lock; A commits; B then recovers, and A's work exists exactly once.
    (e) A heartbeat blocked by the long transaction doesn't let anyone take over meanwhile."""
    job_id, token, worker = _claimed()
    worker._leases[job_id] = token
    writing, release = threading.Event(), threading.Event()

    def a_transaction():
        with jobs.fenced_session(job_id, token) as s:
            audit.record(s, "test.fenced", "job", job_id)
            s.flush()
            writing.set()
            assert release.wait(timeout=8)

    a, a_out = _in_thread(a_transaction)
    assert writing.wait(timeout=5)
    future = datetime.now(timezone.utc) + timedelta(minutes=5)  # the lease has expired by then
    b, b_out = _in_thread(lambda: jobs.Dispatcher().recover_orphans(now=future))
    h, h_out = _in_thread(worker.heartbeat)
    time.sleep(1.0)
    assert b.is_alive(), "recovery waits for the open fenced transaction"
    assert h.is_alive(), "renewal waits too, and nothing has been taken over meanwhile"
    assert jobs.get_job(job_id).status == "running"
    release.set()
    for t in (a, b, h):
        t.join(timeout=10)
    assert "error" not in a_out and "error" not in b_out and "error" not in h_out, (a_out, b_out, h_out)
    assert _audit_count("test.fenced") == 1, "A's committed work exists exactly once"


@postgres_only
def test_7b_a_lease_taken_before_the_transaction_begins_commits_nothing():
    job_id, token, _ = _claimed()
    _set_lease(job_id, expires_in=-1)
    jobs.Dispatcher().recover_orphans()
    with pytest.raises(jobs.LeaseLost):
        with jobs.fenced_session(job_id, token) as s:
            audit.record(s, "test.fenced", "job", job_id)
    assert _audit_count("test.fenced") == 0


@postgres_only
def test_7c_a_transaction_over_the_time_limit_is_aborted_and_commits_nothing(monkeypatch):
    monkeypatch.setattr(jobs, "TXN_LIMIT_SECONDS", 1)
    job_id, token, _ = _claimed()
    with pytest.raises(DBAPIError):
        with jobs.fenced_session(job_id, token) as s:
            audit.record(s, "test.fenced", "job", job_id)
            s.flush()
            s.execute(text("SELECT pg_sleep(2)"))
    assert _audit_count("test.fenced") == 0
    with jobs.fenced_session(job_id, token) as s:  # the lease is still usable afterwards
        audit.record(s, "test.after", "job", job_id)
    assert _audit_count("test.after") == 1


@postgres_only
def test_7d_a_failed_commit_leaves_nothing_and_the_next_owner_starts_clean():
    """The P0 part of (d): nothing from the failed transaction commits. Resuming a cut-off run
    from stored steps comes with P1's pipeline steps."""
    job_id, token, _ = _claimed()
    with pytest.raises(RuntimeError):
        with jobs.fenced_session(job_id, token) as s:
            audit.record(s, "test.fenced", "job", job_id)
            s.flush()
            raise RuntimeError("connection lost at commit")
    assert _audit_count("test.fenced") == 0
    _set_lease(job_id, expires_in=-1)
    assert jobs.Dispatcher().recover_orphans() == 1
    assert jobs.get_job(job_id).status in ("queued", "failed")
