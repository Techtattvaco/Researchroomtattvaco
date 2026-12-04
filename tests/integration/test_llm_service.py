"""LLMService with a fake client: usage logging, cost, failure handling."""

from dataclasses import replace

import pytest

from config import load_settings
from core.database import session_scope
from core.exceptions import AIConfigurationError, AIRateLimitError, AIRefusalError
from core.models import AIUsageLog, ResearchSession
from integrations.llm import LLMResult, LLMUsage
from prompts import HEALTH_CHECK
from prompts.health_check import HealthCheckOutput
from services import llm_service
from services.llm_service import LLMService, build_default_client, estimate_cost


class FakeClient:
    provider = "fake"

    def __init__(self, error: Exception | None = None, usage=LLMUsage(1000, 500, 1500)):
        self.error = error
        self.usage = usage
        self.calls = []

    def generate_structured(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return LLMResult(HealthCheckOutput(status="ok"), "served-model", "resp_1", self.usage, 42)


@pytest.fixture
def settings(monkeypatch, migrated_db):
    monkeypatch.setenv("OPENAI_MODEL", "configured-model")
    return load_settings()


def logs():
    with session_scope() as s:
        return s.query(AIUsageLog).order_by(AIUsageLog.id).all()


def test_success_logs_usage_with_prompt_version(settings):
    client = FakeClient()
    run = LLMService(client, settings).run(HEALTH_CHECK, operation="connection_test")

    assert run.output.status == "ok"
    assert client.calls[0]["model"] == "configured-model"
    assert client.calls[0]["schema"] is HealthCheckOutput
    [entry] = logs()
    assert entry.id == run.usage_log_id
    assert entry.status == "succeeded"
    assert (entry.provider, entry.model) == ("fake", "served-model")
    assert (entry.prompt_name, entry.prompt_version) == ("health_check", HEALTH_CHECK.version)
    assert entry.prompt_hash == HEALTH_CHECK.content_hash
    assert (entry.input_tokens, entry.output_tokens, entry.total_tokens) == (1000, 500, 1500)
    assert entry.latency_ms == 42
    assert entry.cost_usd is None, "no pricing configured → cost unknown, never guessed"


def test_cost_recorded_when_pricing_configured(settings):
    priced = replace(settings, ai_input_cost_per_million=2.0, ai_output_cost_per_million=8.0)
    run = LLMService(FakeClient(), priced).run(HEALTH_CHECK, operation="t")
    assert run.cost_usd == pytest.approx(1000 / 1e6 * 2 + 500 / 1e6 * 8)
    assert logs()[0].cost_usd == pytest.approx(0.006)


def test_cost_unknown_when_tokens_missing(settings):
    priced = replace(settings, ai_input_cost_per_million=2.0, ai_output_cost_per_million=8.0)
    assert estimate_cost(LLMUsage(None, 5, None), priced) is None


def test_failure_is_logged_and_reraised(settings):
    with pytest.raises(AIRateLimitError):
        LLMService(FakeClient(AIRateLimitError("x")), settings).run(HEALTH_CHECK, operation="t")
    [entry] = logs()
    assert entry.status == "failed"
    assert entry.error_type == "AIRateLimitError"
    assert entry.input_tokens is None and entry.cost_usd is None


def test_refusal_is_logged_as_refused(settings):
    with pytest.raises(AIRefusalError):
        LLMService(FakeClient(AIRefusalError("no")), settings).run(HEALTH_CHECK, operation="t")
    assert logs()[0].status == "refused"


def test_links_usage_to_research_session(settings):
    with session_scope() as s:
        rs = ResearchSession(title="t", research_question="q")
        s.add(rs)
        s.flush()
        rs_id = rs.id
    LLMService(FakeClient(), settings).run(HEALTH_CHECK, operation="t", research_session_id=rs_id)
    assert logs()[0].research_session_id == rs_id


def test_missing_model_raises_before_calling_or_logging(migrated_db):
    client = FakeClient()
    with pytest.raises(AIConfigurationError):
        LLMService(client, load_settings()).run(HEALTH_CHECK, operation="t")
    assert client.calls == [] and logs() == []


def test_default_client_requires_key_and_model(monkeypatch, migrated_db):
    with pytest.raises(AIConfigurationError):
        build_default_client(load_settings())
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    monkeypatch.setenv("OPENAI_MODEL", "m")
    assert build_default_client(load_settings()).provider == "openai"


def test_default_client_uses_groq_endpoint(monkeypatch, migrated_db):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-x")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    client = build_default_client(load_settings())
    assert client.provider == "groq"
    assert str(client._client.base_url).rstrip("/") == "https://api.groq.com/openai/v1"
    assert type(client).__name__ == "OpenAIClient"


def test_default_client_uses_chat_completions_for_google(monkeypatch, migrated_db):
    monkeypatch.setenv("AI_PROVIDER", "google")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-x")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-flash-lite-latest")
    client = build_default_client(load_settings())
    assert client.provider == "google"
    assert type(client).__name__ == "ChatCompletionsClient"
    assert str(client._client.base_url).rstrip("/") == "https://generativelanguage.googleapis.com/v1beta/openai"


def test_usage_summary_and_recent(settings):
    service = LLMService(FakeClient(), settings)
    service.run(HEALTH_CHECK, operation="a")
    with pytest.raises(AIRateLimitError):
        LLMService(FakeClient(AIRateLimitError("x")), settings).run(HEALTH_CHECK, operation="b")

    summary = llm_service.usage_summary()
    assert (summary.calls, summary.succeeded) == (2, 1)
    assert (summary.input_tokens, summary.output_tokens) == (1000, 500)
    assert summary.cost_usd is None and summary.unpriced_calls == 1

    recent = llm_service.recent_usage()
    assert [r.operation for r in recent] == ["b", "a"]
    assert recent[1].prompt == f"health_check v{HEALTH_CHECK.version}"


def test_daily_token_cap_refuses_and_logs(settings):
    from dataclasses import replace as dc_replace

    from core.exceptions import AIBudgetExceededError

    # Each call reserves its largest possible usage first, so the cap is never overshot (P0 T11).
    estimate = LLMService.estimate_run(HEALTH_CHECK)
    cap = 1500 + estimate - 1                              # room for one call's reservation, not two
    capped = dc_replace(settings, ai_daily_token_limit=cap)
    service = LLMService(FakeClient(), capped)
    service.run(HEALTH_CHECK, operation="first")          # 1,500 tokens recorded
    client = FakeClient()
    with pytest.raises(AIBudgetExceededError, match="Not enough of today's AI usage limit is left"):
        LLMService(client, capped).run(HEALTH_CHECK, operation="second")
    assert client.calls == [], "the provider is not called when the call might not fit"
    assert logs()[-1].error_type == "AIBudgetExceededError" and logs()[-1].status == "failed"
    assert llm_service.today_usage()[0] == 1500 and llm_service.today_usage()[0] <= cap
    with pytest.raises(AIBudgetExceededError, match="limit has been reached"):
        LLMService(FakeClient(), dc_replace(settings, ai_daily_token_limit=1500)).run(HEALTH_CHECK, operation="third")


def test_daily_cost_cap(settings):
    from dataclasses import replace as dc_replace

    from core.exceptions import AIBudgetExceededError

    estimate_cost_usd = LLMService.estimate_run(HEALTH_CHECK) / 1e6 * 8.0  # reserved at the higher price
    priced = dc_replace(settings, ai_input_cost_per_million=2.0, ai_output_cost_per_million=8.0,
                        ai_daily_cost_limit_usd=0.006 + estimate_cost_usd - 1e-6)
    LLMService(FakeClient(), priced).run(HEALTH_CHECK, operation="a")   # costs $0.006
    with pytest.raises(AIBudgetExceededError, match="spending limit"):
        LLMService(FakeClient(), priced).run(HEALTH_CHECK, operation="b")


def test_no_caps_by_default(settings):
    assert settings.ai_daily_token_limit is None and settings.ai_daily_cost_limit_usd is None
