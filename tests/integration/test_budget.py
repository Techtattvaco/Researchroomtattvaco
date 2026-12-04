"""The daily AI budget: caps without overshoot, per-person shares, borrowing, reservations and
owner overrides (P0 T11; PRODUCT_AUDIT.md §C8.2 budget tests (a)–(f) and AC)."""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from config import load_settings
from core.access import PermissionDeniedError, acting_as
from core.database import session_scope
from core.exceptions import AIBudgetExceededError, AIRateLimitError
from core.models import AIBudgetReservation, AIUsageLog, AuditLog
from prompts import HEALTH_CHECK
from services import budget_service
from services.budget_service import BudgetRefused
from services.llm_service import LLMService
from tests.integration import test_api
from tests.integration.test_agents import make_user
from tests.integration.test_llm_service import FakeClient

oidc = test_api.oidc  # the signed-in API client fixture


@pytest.fixture
def settings(monkeypatch, migrated_db):
    monkeypatch.setenv("OPENAI_MODEL", "configured-model")
    return replace(load_settings(), ai_daily_token_limit=1000, ai_user_daily_share=0.40, ai_shared_reserve=0.25)


def _used(actor_id, tokens):
    """Record usage already made today by ``actor_id``."""
    with session_scope() as s:
        s.add(AIUsageLog(operation="earlier", provider="fake", model="m", prompt_name="p", prompt_version=1,
                         prompt_hash="h", status="succeeded", total_tokens=tokens, actor_id=actor_id))


def _held() -> int:
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(AIBudgetReservation))


def _concurrently(n, fn):
    results, barrier = [], threading.Barrier(n)

    def worker():
        barrier.wait()
        try:
            results.append(fn())
        except BudgetRefused as exc:
            results.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results


def test_a_concurrent_calls_never_exceed_the_workspace_cap(settings):
    open_settings = replace(settings, ai_user_daily_share=1.0)
    results = _concurrently(10, lambda: budget_service.reserve(open_settings, tokens=100, cost_usd=None, actor_id=None))
    admitted = [r for r in results if not isinstance(r, BudgetRefused)]
    refused = [r for r in results if isinstance(r, BudgetRefused)]
    assert len(admitted) * 100 <= 1000 and len(admitted) == 10  # exactly fits: 10 × 100 = 1,000
    results = _concurrently(4, lambda: budget_service.reserve(open_settings, tokens=100, cost_usd=None, actor_id=None))
    refused = [r for r in results if isinstance(r, BudgetRefused)]
    assert len(refused) == 4 and "Today's AI usage limit has been reached" in str(refused[0])


def test_a_partly_full_day_admits_only_what_fits(settings):
    open_settings = replace(settings, ai_user_daily_share=1.0)
    _used(None, 450)
    results = _concurrently(10, lambda: budget_service.reserve(open_settings, tokens=100, cost_usd=None, actor_id=None))
    admitted = [r for r in results if not isinstance(r, BudgetRefused)]
    assert len(admitted) == 5, "450 used + 5 × 100 reserved = 950; a sixth would pass 1,000"


def test_b_a_person_near_their_share_gets_at_most_one_of_two_parallel_calls(settings):
    person = make_user("res@example.test", "researcher")
    _used(person.user_id, 320)  # 32% of the cap; share is 40%
    no_borrowing = replace(settings, ai_shared_reserve=0.9)
    results = _concurrently(2, lambda: budget_service.reserve(no_borrowing, tokens=50, cost_usd=None,
                                                              actor_id=person.user_id))
    assert sum(not isinstance(r, BudgetRefused) for r in results) == 1
    refused = next(r for r in results if isinstance(r, BudgetRefused))
    assert "your share of today's AI budget (40%" in str(refused)


def test_c_borrowing_stops_exactly_at_the_reserve(settings):
    person = make_user("res@example.test", "researcher")
    _used(person.user_id, 400)  # at their 40% share
    first = budget_service.reserve(settings, tokens=300, cost_usd=None, actor_id=person.user_id)
    assert first.borrowed, "unused capacity above the reserve may be borrowed"
    last = budget_service.reserve(settings, tokens=50, cost_usd=None, actor_id=person.user_id)
    assert last.borrowed  # 1,000 - 750 = 250 left: exactly the 25% reserve
    with pytest.raises(BudgetRefused, match="your share"):
        budget_service.reserve(settings, tokens=1, cost_usd=None, actor_id=person.user_id)
    other = make_user("ed@example.test", "editor")
    assert budget_service.reserve(settings, tokens=200, cost_usd=None, actor_id=other.user_id), \
        "the reserve stays available to others"


def test_d_an_expired_reservation_frees_its_budget(settings):
    open_settings = replace(settings, ai_user_daily_share=1.0)
    with session_scope() as s:
        s.add(AIBudgetReservation(actor_id=None, tokens=900, cost_usd=None,
                                  expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    assert budget_service.reserve(open_settings, tokens=900, cost_usd=None, actor_id=None)
    assert _held() == 1, "the expired one was cleared"


class _Watching(FakeClient):
    """Notes how many reservations are held while it is being called."""

    def __init__(self, provider, error=None):
        super().__init__(error)
        self.provider, self.held = provider, []

    def generate_structured(self, **kwargs):
        self.held.append(_held())
        return super().generate_structured(**kwargs)


def test_e_fallback_attempts_reserve_and_settle_separately(settings):
    main, backup = _Watching("main", AIRateLimitError("429")), _Watching("backup")
    big = replace(settings, ai_daily_token_limit=100_000)
    LLMService(main, big, fallback=backup).run(HEALTH_CHECK, operation="t")
    assert main.held == [1] and backup.held == [1], "one reservation each; the first was released"
    assert _held() == 0
    with session_scope() as s:
        assert [r.status for r in s.scalars(select(AIUsageLog).order_by(AIUsageLog.id))] == ["failed", "succeeded"]


def test_f_settling_releases_the_estimate_and_keeps_the_actual(settings):
    big = replace(settings, ai_daily_token_limit=100_000)
    estimate = LLMService.estimate_run(HEALTH_CHECK)
    assert estimate > 1500
    LLMService(FakeClient(), big).run(HEALTH_CHECK, operation="t")  # actually uses 1,500
    assert _held() == 0
    with session_scope() as s:
        assert s.scalar(select(func.sum(AIUsageLog.total_tokens))) == 1500


def test_failed_call_releases_its_reservation(settings):
    with pytest.raises(AIRateLimitError):
        LLMService(FakeClient(AIRateLimitError("429")), replace(settings, ai_daily_token_limit=100_000)).run(
            HEALTH_CHECK, operation="t")
    assert _held() == 0


def test_usage_rows_record_the_person_and_borrowing(settings):
    person = make_user("res@example.test", "researcher")
    big = replace(settings, ai_daily_token_limit=100_000)
    _used(person.user_id, 40_000)  # at their share; plenty of unused capacity above the reserve
    with acting_as(person):
        LLMService(FakeClient(), big).run(HEALTH_CHECK, operation="borrowing")
    with session_scope() as s:
        row = s.scalars(select(AIUsageLog).where(AIUsageLog.operation == "borrowing")).one()
        assert (row.actor_id, row.budget_borrowed) == (person.user_id, True)


def test_a_refused_call_is_logged_and_the_provider_is_not_called(settings):
    person = make_user("res@example.test", "researcher")
    _used(person.user_id, 40_000)
    client = FakeClient()
    with acting_as(person), pytest.raises(AIBudgetExceededError, match="your share"):
        LLMService(client, replace(settings, ai_daily_token_limit=100_000, ai_shared_reserve=0.9)).run(
            HEALTH_CHECK, operation="t")
    assert client.calls == []
    with session_scope() as s:
        last = s.scalars(select(AIUsageLog).order_by(AIUsageLog.id.desc())).first()
        assert (last.error_type, last.actor_id) == ("AIBudgetExceededError", person.user_id)


def test_no_caps_means_no_reservations(settings):
    assert budget_service.reserve(replace(settings, ai_daily_token_limit=None), tokens=10**9,
                                  cost_usd=None, actor_id=None).id is None


# --- Owner overrides ---------------------------------------------------------------------------


def test_an_owner_override_changes_the_share_and_is_audited(settings):
    person = make_user("res@example.test", "researcher")
    _used(person.user_id, 400)
    no_borrowing = replace(settings, ai_shared_reserve=0.9)
    with pytest.raises(BudgetRefused):
        budget_service.reserve(no_borrowing, tokens=100, cost_usd=None, actor_id=person.user_id)
    budget_service.set_share(person.user_id, 0.6, "Deadline week for the monsoon film")
    assert budget_service.reserve(no_borrowing, tokens=100, cost_usd=None, actor_id=person.user_id)
    assert budget_service.get_share(person.user_id, no_borrowing).share == 0.6
    with session_scope() as s:
        entry = s.scalars(select(AuditLog).where(AuditLog.action == "ai_budget.share_set")).one()
        assert entry.details["after"]["share"] == 0.6 and entry.details["reason"].startswith("Deadline")
    budget_service.clear_share(person.user_id, "Deadline passed")
    assert budget_service.get_share(person.user_id, no_borrowing).is_override is False


def test_an_expired_override_no_longer_applies(settings):
    person = make_user("res@example.test", "researcher")
    budget_service.set_share(person.user_id, 0.9, "Short boost", datetime.now(timezone.utc) + timedelta(hours=1))
    from core.models import AIBudgetOverride
    with session_scope() as s:
        s.scalars(select(AIBudgetOverride)).one().expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    assert budget_service.get_share(person.user_id, settings).share == 0.40


def test_only_owners_set_shares_and_values_are_checked(settings):
    person = make_user("res@example.test", "researcher")
    admin = make_user("admin@example.test", "admin")
    with acting_as(admin), pytest.raises(PermissionDeniedError):
        budget_service.set_share(person.user_id, 0.5, "Not allowed")
    with pytest.raises(BudgetRefused, match="between 0.05 and 1.0"):
        budget_service.set_share(person.user_id, 1.5, "Too much")
    with pytest.raises(BudgetRefused, match="reason"):
        budget_service.set_share(person.user_id, 0.5, "")


def test_owner_sets_a_share_over_http_and_others_cannot(oidc):
    from tests.integration.test_api import bearer, token
    from core.models import User

    with session_scope() as s:
        res_id = s.scalars(select(User).where(User.email == "res@example.test")).one().id
    owner, res = bearer(token("owner@example.test")), bearer(token("res@example.test"))
    url = f"/api/v1/users/{res_id}/ai-share"
    assert oidc.get(url, headers=owner).json()["share"] == 0.40
    r = oidc.post(url, headers=owner, json={"share": 0.7, "reason": "Edit week"})
    assert r.status_code == 200 and r.json()["is_override"] is True
    assert oidc.post(url, headers=res, json={"share": 1.0, "reason": "Mine"}).status_code == 403
    assert oidc.post(url, headers=owner, json={"share": 2.0, "reason": "Too much"}).status_code == 422
    cleared = oidc.post(url, headers=owner, json={"share": None, "reason": "Back to normal"}).json()
    assert cleared["is_override"] is False
