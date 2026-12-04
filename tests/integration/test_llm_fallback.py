"""Automatic fallback in LLMService: Google first, then Groq (or any configured pair).

Fake clients only; no network. Checks which errors switch provider, that every attempt is
logged against the provider that made it, the cooldown, streaming, and agent turns.
"""

from dataclasses import replace

import pytest

from config import load_settings
from core.database import session_scope
from core.exceptions import (
    AIAuthenticationError,
    AIBudgetExceededError,
    AIRateLimitError,
    AIRefusalError,
    AIResponseError,
    AIServiceError,
)
from core.models import AIUsageLog
from integrations.llm import LLMResult, LLMUsage, StreamEnd, ToolCall, ToolTurn, user_item
from prompts import HEALTH_CHECK
from prompts.copilot import COPILOT_ANSWER
from prompts.health_check import HealthCheckOutput
from services import llm_service
from services.llm_service import LLMService

USAGE = LLMUsage(100, 50, 150)


class Fake:
    """A provider that fails with the queued errors, then succeeds."""

    def __init__(self, provider: str, *errors: Exception, text: tuple[str, ...] = ("answer",)):
        self.provider = provider
        self.errors = list(errors)
        self.text = text
        self.calls: list[dict] = []

    def _maybe_fail(self, kwargs):
        self.calls.append(kwargs)
        if self.errors:
            raise self.errors.pop(0)

    def generate_structured(self, **kwargs):
        self._maybe_fail(kwargs)
        return LLMResult(HealthCheckOutput(status="ok"), f"{self.provider}-served", "r1", USAGE, 5)

    def generate_with_tools(self, **kwargs):
        self._maybe_fail(kwargs)
        return ToolTurn((ToolCall("c1", "finish", "{}"),), None, (), f"{self.provider}-served", "r2", USAGE, 5)

    def stream_text(self, **kwargs):
        self.calls.append(kwargs)
        for piece in self.text:
            yield piece
        if self.errors:
            raise self.errors.pop(0)
        yield StreamEnd(f"{self.provider}-served", "r3", USAGE, 5)


@pytest.fixture
def settings(monkeypatch, migrated_db):
    monkeypatch.setenv("AI_PROVIDER", "google")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-x")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-main")
    monkeypatch.setenv("AI_FALLBACK_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-x")
    monkeypatch.setenv("GROQ_MODEL", "groq-backup")
    monkeypatch.setenv("AI_INPUT_COST_PER_MILLION", "1")
    monkeypatch.setenv("AI_OUTPUT_COST_PER_MILLION", "1")
    llm_service.reset_fallback_state()
    yield load_settings()
    llm_service.reset_fallback_state()


EXPECTED_AT_ONE_DOLLAR = (USAGE.input_tokens + USAGE.output_tokens) / 1e6  # $1 per million both ways


def test_backup_uses_its_own_prices_when_set(settings):
    from dataclasses import replace

    priced = replace(settings, ai_fallback_input_cost_per_million=3.0, ai_fallback_output_cost_per_million=5.0)
    run = service(priced, Fake("google", AIRateLimitError("429")), Fake("groq")).run(HEALTH_CHECK, operation="t")
    assert run.cost_usd == pytest.approx(USAGE.input_tokens / 1e6 * 3 + USAGE.output_tokens / 1e6 * 5)


def test_cost_cap_trips_on_backup_only_usage(settings):
    """SR-07: a day served only by the backup provider still counts toward the cost cap."""
    from dataclasses import replace

    from core.exceptions import AIBudgetExceededError

    reserve_usd = LLMService.estimate_run(HEALTH_CHECK) / 1e6  # each attempt reserves its worst case at $1/M
    # Room for two backup-served calls plus one reservation; before SR-07 they counted as $0.
    capped = replace(settings, ai_daily_cost_limit_usd=2 * EXPECTED_AT_ONE_DOLLAR + reserve_usd - 1e-9)
    for _ in range(2):
        llm_service.reset_fallback_state()
        service(capped, Fake("google", AIRateLimitError("429")), Fake("groq")).run(HEALTH_CHECK, operation="t")
    llm_service.reset_fallback_state()
    with pytest.raises(AIBudgetExceededError):
        service(capped, Fake("google", AIRateLimitError("429")), Fake("groq")).run(HEALTH_CHECK, operation="t")


def test_no_prices_at_all_means_cost_unknown(settings):
    from dataclasses import replace

    unpriced = replace(settings, ai_input_cost_per_million=None, ai_output_cost_per_million=None)
    run = service(unpriced, Fake("google", AIRateLimitError("429")), Fake("groq")).run(HEALTH_CHECK, operation="t")
    assert run.cost_usd is None


def service(settings, main, backup):
    return LLMService(client=main, settings=settings, fallback=backup)


def rows():
    with session_scope() as s:
        return [(r.provider, r.model, r.status, r.error_type, r.cost_usd)
                for r in s.query(AIUsageLog).order_by(AIUsageLog.id)]


@pytest.mark.parametrize("error", [AIRateLimitError("429"), AIServiceError("503 high demand")])
def test_rate_limit_or_outage_falls_back_and_logs_both_attempts(settings, error):
    main, backup = Fake("google", error), Fake("groq")
    run = service(settings, main, backup).run(HEALTH_CHECK, operation="connection_test")
    assert run.model == "groq-served"
    assert main.calls[0]["model"] == "gemini-main" and backup.calls[0]["model"] == "groq-backup"
    assert rows() == [
        ("google", "gemini-main", "failed", type(error).__name__, None),
        # SR-07: no backup prices are set, so the backup is charged at the highest configured price
        ("groq", "groq-served", "succeeded", None, pytest.approx(EXPECTED_AT_ONE_DOLLAR)),
    ]
    assert run.cost_usd == pytest.approx(EXPECTED_AT_ONE_DOLLAR)


def test_main_provider_success_never_touches_backup(settings):
    main, backup = Fake("google"), Fake("groq")
    run = service(settings, main, backup).run(HEALTH_CHECK, operation="connection_test")
    assert run.model == "google-served" and backup.calls == []
    assert run.cost_usd is not None  # main provider: configured prices apply


@pytest.mark.parametrize("error", [AIRefusalError("no"), AIResponseError("bad output"),
                                   AIAuthenticationError("bad key or model")])
def test_other_failures_do_not_switch_provider(settings, error):
    main, backup = Fake("google", error), Fake("groq")
    with pytest.raises(type(error)):
        service(settings, main, backup).run(HEALTH_CHECK, operation="connection_test")
    assert backup.calls == []
    assert len(rows()) == 1


def test_both_providers_down_raises_the_last_error(settings):
    main, backup = Fake("google", AIServiceError("503")), Fake("groq", AIRateLimitError("429"))
    with pytest.raises(AIRateLimitError):
        service(settings, main, backup).run(HEALTH_CHECK, operation="connection_test")
    assert [r[:3] for r in rows()] == [("google", "gemini-main", "failed"), ("groq", "groq-backup", "failed")]


def test_busy_provider_is_skipped_during_cooldown(settings):
    main, backup = Fake("google", AIServiceError("503")), Fake("groq")
    svc = service(settings, main, backup)
    svc.run(HEALTH_CHECK, operation="first")
    svc.run(HEALTH_CHECK, operation="second")
    assert len(main.calls) == 1 and len(backup.calls) == 2  # second call went straight to Groq

    llm_service.reset_fallback_state()  # cooldown over
    svc.run(HEALTH_CHECK, operation="third")
    assert len(main.calls) == 2


def test_cooldown_is_configurable(monkeypatch, settings):
    settings = replace(settings, ai_fallback_cooldown_seconds=0)
    main, backup = Fake("google", AIServiceError("503")), Fake("groq")
    svc = service(settings, main, backup)
    svc.run(HEALTH_CHECK, operation="first")
    svc.run(HEALTH_CHECK, operation="second")
    assert len(main.calls) == 2  # no cooldown: Google is tried first again


def test_agent_turn_falls_back_with_the_same_history(settings):
    main, backup = Fake("google", AIRateLimitError("429")), Fake("groq")
    history = [user_item("goal"), {"type": "function_call", "call_id": "a", "name": "s", "arguments": "{}",
                                   "extra_content": {"google": {"thought_signature": "sig"}}}]
    step = service(settings, main, backup).run_tool_step(
        HEALTH_CHECK, operation="agent:scout", input_items=history, tools=[])
    assert step.turn.model == "groq-served"
    assert backup.calls[0]["input_items"] is history


def test_stream_falls_back_only_before_any_text(settings):
    main, backup = Fake("google", AIServiceError("503"), text=()), Fake("groq", text=("Hello", " there"))
    out = list(service(settings, main, backup).stream_text(
        COPILOT_ANSWER, operation="copilot", variables=_copilot_vars()))
    assert out[:2] == ["Hello", " there"] and out[-1].model == "groq-served"


def test_stream_failing_mid_answer_is_not_repeated_elsewhere(settings):
    main, backup = Fake("google", AIServiceError("dropped"), text=("Half an ans",)), Fake("groq")
    received = []
    with pytest.raises(AIServiceError):
        for item in service(settings, main, backup).stream_text(
                COPILOT_ANSWER, operation="copilot", variables=_copilot_vars()):
            received.append(item)
    assert received == ["Half an ans"] and backup.calls == []


def test_budget_limit_is_not_bypassed_by_fallback(settings):
    settings = replace(settings, ai_daily_token_limit=USAGE.total_tokens + LLMService.estimate_run(HEALTH_CHECK) - 1)
    main, backup = Fake("google"), Fake("groq")
    svc = service(settings, main, backup)
    svc.run(HEALTH_CHECK, operation="first")
    with pytest.raises(AIBudgetExceededError):
        svc.run(HEALTH_CHECK, operation="second")
    assert len(main.calls) == 1 and backup.calls == []


def test_no_fallback_configured_behaves_as_before(monkeypatch, migrated_db):
    monkeypatch.setenv("OPENAI_MODEL", "m")
    main = Fake("openai", AIRateLimitError("429"))
    with pytest.raises(AIRateLimitError):
        LLMService(client=main, settings=load_settings()).run(HEALTH_CHECK, operation="connection_test")


def test_injected_client_never_builds_a_backup_from_the_environment(settings):
    svc = LLMService(client=Fake("google"), settings=settings)
    assert svc.fallback_client is None


def test_default_service_builds_both_clients(settings):
    svc = LLMService(settings=settings)
    assert (svc.client.provider, type(svc.client).__name__) == ("google", "ChatCompletionsClient")
    assert (svc.fallback_client.provider, type(svc.fallback_client).__name__) == ("groq", "OpenAIClient")


def _copilot_vars() -> dict:
    return {name: "x" for name in COPILOT_ANSWER.required_variables}
