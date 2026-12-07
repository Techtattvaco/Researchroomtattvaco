"""Per-person rate limits (P0 T12, decision D-28; PRODUCT_AUDIT.md §C8.2).

AI-starting requests per 10 minutes, uploads per hour, one active run per person and per
research session, and the RATE_LIMITS_ENABLED switch. Runs on SQLite and PostgreSQL.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from agents import jobs, runtime
from agents.scout import SCOUT
from config import reset_settings_cache
from core.access import acting_as
from core.database import session_scope
from core.models import RateLimitEvent
from services import rate_limit_service as rl
from services.evidence_service import RuleViolation
from services.rate_limit_service import RateLimited
from tests.integration import test_api
from tests.integration.test_agents import make_user, session_id  # noqa: F401
from tests.integration.test_api import bearer, token
from tests.integration.test_api_documents import setup_session, upload

oidc = test_api.oidc  # the signed-in API client fixture


@pytest.fixture
def limits(monkeypatch, migrated_db):
    def set_(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, str(value))
        reset_settings_cache()
    set_(AI_REQUESTS_PER_10_MINUTES=3, UPLOADS_PER_HOUR=2)
    return set_


def _events(kind=None) -> int:
    with session_scope() as s:
        q = select(func.count()).select_from(RateLimitEvent)
        return s.scalar(q.where(RateLimitEvent.kind == kind) if kind else q)


def test_ai_requests_are_limited_per_person_with_a_plain_message(limits):
    a, b = make_user("a@example.test", "researcher"), make_user("b@example.test", "researcher")
    with acting_as(a):
        for _ in range(3):
            rl.count(rl.AI)
        with pytest.raises(RateLimited) as refused:
            rl.count(rl.AI)
    assert "You've started 3 AI requests in the last 10 minutes" in str(refused.value)
    assert "Try again in about 10 minutes" in str(refused.value)
    assert 0 < refused.value.retry_after_seconds <= 600
    assert _events(rl.AI) == 3, "a refused request isn't counted"
    with acting_as(b):
        rl.count(rl.AI)  # someone else is unaffected


def test_the_window_slides(limits):
    a = make_user("a@example.test", "researcher")
    with acting_as(a):
        for _ in range(3):
            rl.count(rl.AI)
        with session_scope() as s:  # the first two were 11 minutes ago
            first_two = s.scalars(select(RateLimitEvent.id).order_by(RateLimitEvent.id).limit(2)).all()
            s.execute(update(RateLimitEvent).where(RateLimitEvent.id.in_(first_two))
                      .values(created_at=datetime.now(timezone.utc) - timedelta(minutes=11)))
        rl.count(rl.AI)
        rl.count(rl.AI)
        with pytest.raises(RateLimited):
            rl.count(rl.AI)
    assert _events(rl.AI) == 3, "rows outside the window were cleared"


def test_background_jobs_and_unattended_work_are_not_counted(limits):
    a = make_user("a@example.test", "researcher")
    ctx = jobs._current_lease.set(jobs._Lease(1, "t"))
    try:
        with acting_as(a):
            for _ in range(10):
                rl.count(rl.AI)
    finally:
        jobs._current_lease.reset(ctx)
    for _ in range(10):
        rl.count(rl.AI)  # no person (local development)
    assert _events() == 0


def test_the_switch_turns_the_new_limits_off(limits, session_id):  # noqa: F811
    limits(RATE_LIMITS_ENABLED="false")
    a, b = make_user("a@example.test", "researcher"), make_user("b@example.test", "researcher")
    with acting_as(a):
        for _ in range(10):
            rl.count(rl.AI)
        runtime.create_run(SCOUT, goal="one", research_session_id=session_id)
        with pytest.raises(RuleViolation, match="already have an agent running"):
            runtime.create_run(SCOUT, goal="two")  # the existing per-person rule stays on
    with acting_as(b):
        runtime.create_run(SCOUT, goal="same session", research_session_id=session_id)
    assert _events() == 0


def test_one_active_run_per_session(limits, session_id):  # noqa: F811
    a, b = make_user("a@example.test", "researcher"), make_user("b@example.test", "researcher")
    with acting_as(a):
        run_id = runtime.create_run(SCOUT, goal="first", research_session_id=session_id)
    with acting_as(b), pytest.raises(RuleViolation, match="already running in this research session"):
        runtime.create_run(SCOUT, goal="second", research_session_id=session_id)
    jobs.fail_run(run_id, "done")
    with acting_as(b):
        runtime.create_run(SCOUT, goal="now free", research_session_id=session_id)


def test_starting_a_run_counts_as_an_ai_request(limits):
    a = make_user("a@example.test", "researcher")
    with acting_as(a):
        for i in range(3):
            run_id = runtime.create_run(SCOUT, goal=f"run {i}")
            jobs.fail_run(run_id, "done")
        with pytest.raises(RateLimited):
            runtime.create_run(SCOUT, goal="one too many")


def test_scheduled_runs_and_runs_inside_jobs_are_not_checked(limits, session_id):  # noqa: F811
    a = make_user("a@example.test", "researcher")
    with acting_as(a):
        runtime.create_run(SCOUT, goal="outer", research_session_id=session_id)
        runtime.create_run(SCOUT, goal="nightly", on_request=False)
        ctx = jobs._current_lease.set(jobs._Lease(1, "t"))
        try:  # e.g. Deep research's inner Scout run, in the same session, while the outer runs
            runtime.create_run(SCOUT, goal="inner", research_session_id=session_id)
        finally:
            jobs._current_lease.reset(ctx)
    assert _events(rl.AI) == 1


def test_parallel_requests_cannot_slip_under_the_limit(limits):
    a = make_user("a@example.test", "researcher")
    results, barrier = [], threading.Barrier(8)

    def worker():
        barrier.wait()
        try:
            with acting_as(a):
                rl.count(rl.AI)
            results.append("ok")
        except RateLimited:
            results.append("refused")

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(results) == ["ok"] * 3 + ["refused"] * 5
    assert _events(rl.AI) == 3


def test_uploads_are_limited_over_http_with_retry_after(oidc, limits):
    h = bearer(token("res@example.test"))
    sid, src = setup_session(oidc, h)
    assert upload(oidc, h, sid, src).status_code == 201
    assert upload(oidc, h, sid, src, name="second.pdf").status_code in (200, 201)
    r = upload(oidc, h, sid, src, name="third.pdf")
    assert r.status_code == 429 and "You've uploaded 2 files in the last hour" in r.json()["message"]
    assert 0 < int(r.headers["Retry-After"]) <= 3600


def test_ai_requests_are_limited_over_http(oidc, limits):
    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=test_api.NEW_SESSION, headers=h).json()["id"]
    with session_scope() as s:
        s.add_all([RateLimitEvent(actor_id=_user_id("res@example.test"), kind=rl.AI) for _ in range(3)])
    r = oidc.post(f"/api/v1/research/sessions/{sid}/plan", headers=h)
    assert r.status_code == 429 and "AI requests in the last 10 minutes" in r.json()["message"]
    assert "Retry-After" in r.headers


def _user_id(email: str) -> int:
    from core.models import User

    with session_scope() as s:
        return s.scalars(select(User.id).where(User.email == email)).one()
