"""Application-facing AI service.

All model calls in Research Room go through ``LLMService.run``. It renders a
versioned prompt, calls the configured ``LLMClient``, validates structured
output, and records one ``ai_usage_logs`` row per call — including failures.

AI output returned from here is unreviewed model output. Callers must store it
as AI-generated and must never treat it as evidence or as a verified fact.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Generic, TypeVar

from pydantic import BaseModel

from config import Settings, get_settings
from core.database import session_scope
from core.enums import AIRunStatus
from core.exceptions import AIBudgetExceededError, AIConfigurationError, AIError, AIRefusalError, AIResponseError
from core.logging_config import get_logger
from core.models import AIUsageLog
from core.access import requires
from integrations.llm import LLMClient, LLMUsage, StreamEnd, ToolSpec, ToolTurn, user_item
from prompts import HEALTH_CHECK, PromptTemplate
from repositories import ai_usage_repository as repo

T = TypeVar("T", bound=BaseModel)
log = get_logger("llm_service")


@dataclass(frozen=True)
class AIRun(Generic[T]):
    output: T
    model: str
    prompt_name: str
    prompt_version: int
    usage: LLMUsage
    cost_usd: float | None
    latency_ms: int
    usage_log_id: int


@dataclass(frozen=True)
class ToolStep:
    turn: ToolTurn
    cost_usd: float | None
    usage_log_id: int


@dataclass(frozen=True)
class StreamedText:
    """The last item of ``LLMService.stream_text``: what the call used and where it was logged."""

    model: str
    usage: LLMUsage
    cost_usd: float | None
    latency_ms: int
    usage_log_id: int


@dataclass(frozen=True)
class UsageSummary:
    calls: int
    succeeded: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    unpriced_calls: int


@dataclass(frozen=True)
class UsageLogView:
    created_at: datetime
    operation: str
    model: str
    prompt: str
    status: str
    error_type: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int | None


def estimate_cost(usage: LLMUsage, settings: Settings) -> float | None:
    """Cost from configured prices; None when prices or token counts are unknown."""
    if not settings.ai_pricing_configured:
        return None
    if usage.input_tokens is None or usage.output_tokens is None:
        return None
    return round(
        usage.input_tokens / 1_000_000 * settings.ai_input_cost_per_million
        + usage.output_tokens / 1_000_000 * settings.ai_output_cost_per_million,
        8,
    )


def build_default_client(settings: Settings | None = None) -> LLMClient:
    settings = settings or get_settings()
    if not settings.ai_ready:
        provider = settings.provider
        raise AIConfigurationError(f"{provider.api_key_env} and {provider.model_env} must both be set")
    if settings.provider.api == "chat":
        from integrations.chat_client import ChatCompletionsClient as client_class
    else:
        from integrations.openai_client import OpenAIClient as client_class

    return client_class(
        settings.ai_api_key,
        provider=settings.provider.key,
        base_url=settings.provider.base_url,
        timeout_seconds=settings.ai_timeout_seconds,
        max_retries=settings.ai_max_retries,
    )


class LLMService:
    def __init__(self, client: LLMClient | None = None, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = client

    @property
    def client(self) -> LLMClient:
        if self._client is None:
            self._client = build_default_client(self._settings)
        return self._client

    def run(
        self,
        template: PromptTemplate,
        *,
        operation: str,
        research_session_id: int | None = None,
        **variables: str,
    ) -> AIRun:
        model = self._settings.ai_model
        if not model:
            raise AIConfigurationError(f"{self._settings.provider.model_env} is not set")
        rendered = template.render(**variables)
        self._check_budget(template, operation, research_session_id)
        client = self.client

        base = dict(
            operation=operation,
            provider=client.provider,
            model=model,
            prompt_name=template.name,
            prompt_version=template.version,
            prompt_hash=template.content_hash,
            research_session_id=research_session_id,
        )
        try:
            result = client.generate_structured(
                model=model,
                instructions=rendered.instructions,
                input_text=rendered.input_text,
                schema=template.output_schema,
                max_output_tokens=template.max_output_tokens,
            )
        except AIError as exc:
            status = AIRunStatus.REFUSED if isinstance(exc, AIRefusalError) else AIRunStatus.FAILED
            self._record(AIUsageLog(**base, status=status, error_type=exc.__class__.__name__))
            log.warning("AI call failed: operation=%s prompt=%s v%s error=%s",
                        operation, template.name, template.version, exc.__class__.__name__)
            raise

        cost = estimate_cost(result.usage, self._settings)
        entry = self._record(
            AIUsageLog(
                **{**base, "model": result.model},
                status=AIRunStatus.SUCCEEDED,
                response_id=result.response_id,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                total_tokens=result.usage.total_tokens,
                cost_usd=cost,
                latency_ms=result.latency_ms,
            )
        )
        log.info("AI call ok: operation=%s prompt=%s v%s tokens=%s/%s latency=%sms",
                 operation, template.name, template.version,
                 result.usage.input_tokens, result.usage.output_tokens, result.latency_ms)
        return AIRun(
            output=result.output,
            model=result.model,
            prompt_name=template.name,
            prompt_version=template.version,
            usage=result.usage,
            cost_usd=cost,
            latency_ms=result.latency_ms,
            usage_log_id=entry.id,
        )

    def run_tool_step(
        self,
        template: PromptTemplate,
        *,
        operation: str,
        input_items: list[dict],
        tools: list[ToolSpec],
        research_session_id: int | None = None,
    ) -> ToolStep:
        """One agent turn: same budget check and usage logging as ``run``.

        ``template`` supplies the agent's versioned instructions; the conversation so far
        is ``input_items``. Returns the model's tool calls (or text) plus the usage log id.
        """
        model = self._settings.ai_model
        if not model:
            raise AIConfigurationError(f"{self._settings.provider.model_env} is not set")
        self._check_budget(template, operation, research_session_id)
        client = self.client
        base = dict(operation=operation, provider=client.provider, model=model, prompt_name=template.name,
                    prompt_version=template.version, prompt_hash=template.content_hash,
                    research_session_id=research_session_id)
        try:
            turn = client.generate_with_tools(model=model, instructions=template.instructions,
                                              input_items=input_items, tools=tools,
                                              max_output_tokens=template.max_output_tokens)
        except AIError as exc:
            status = AIRunStatus.REFUSED if isinstance(exc, AIRefusalError) else AIRunStatus.FAILED
            self._record(AIUsageLog(**base, status=status, error_type=exc.__class__.__name__))
            log.warning("AI tool step failed: operation=%s prompt=%s v%s error=%s",
                        operation, template.name, template.version, exc.__class__.__name__)
            raise
        cost = estimate_cost(turn.usage, self._settings)
        entry = self._record(AIUsageLog(
            **{**base, "model": turn.model}, status=AIRunStatus.SUCCEEDED, response_id=turn.response_id,
            input_tokens=turn.usage.input_tokens, output_tokens=turn.usage.output_tokens,
            total_tokens=turn.usage.total_tokens, cost_usd=cost, latency_ms=turn.latency_ms,
        ))
        log.info("AI tool step ok: operation=%s prompt=%s v%s tools=%s tokens=%s/%s latency=%sms",
                 operation, template.name, template.version, [c.name for c in turn.tool_calls],
                 turn.usage.input_tokens, turn.usage.output_tokens, turn.latency_ms)
        return ToolStep(turn=turn, cost_usd=cost, usage_log_id=entry.id)

    def stream_text(
        self,
        template: PromptTemplate,
        *,
        operation: str,
        variables: dict[str, str],
        research_session_id: int | None = None,
    ) -> Iterator[str | StreamedText]:
        """A streamed plain-text answer: text deltas, then one ``StreamedText``.

        Same budget check and usage logging as ``run``: one ``ai_usage_logs`` row per call,
        written when the stream ends or fails. The text is unreviewed model output; callers
        must check it before showing or storing it (the Copilot drops uncited sentences).
        """
        model = self._settings.ai_model
        if not model:
            raise AIConfigurationError(f"{self._settings.provider.model_env} is not set")
        rendered = template.render(**variables)
        self._check_budget(template, operation, research_session_id)
        client = self.client
        base = dict(operation=operation, provider=client.provider, model=model, prompt_name=template.name,
                    prompt_version=template.version, prompt_hash=template.content_hash,
                    research_session_id=research_session_id)
        end: StreamEnd | None = None
        try:
            for item in client.stream_text(model=model, instructions=rendered.instructions,
                                           input_items=[user_item(rendered.input_text)],
                                           max_output_tokens=template.max_output_tokens):
                if isinstance(item, StreamEnd):
                    end = item
                else:
                    yield item
            if end is None:
                raise AIResponseError("The stream ended without a final response")
        except AIError as exc:
            status = AIRunStatus.REFUSED if isinstance(exc, AIRefusalError) else AIRunStatus.FAILED
            self._record(AIUsageLog(**base, status=status, error_type=exc.__class__.__name__))
            log.warning("AI stream failed: operation=%s prompt=%s v%s error=%s",
                        operation, template.name, template.version, exc.__class__.__name__)
            raise
        cost = estimate_cost(end.usage, self._settings)
        entry = self._record(AIUsageLog(
            **{**base, "model": end.model}, status=AIRunStatus.SUCCEEDED, response_id=end.response_id,
            input_tokens=end.usage.input_tokens, output_tokens=end.usage.output_tokens,
            total_tokens=end.usage.total_tokens, cost_usd=cost, latency_ms=end.latency_ms,
        ))
        log.info("AI stream ok: operation=%s prompt=%s v%s tokens=%s/%s latency=%sms",
                 operation, template.name, template.version,
                 end.usage.input_tokens, end.usage.output_tokens, end.latency_ms)
        yield StreamedText(model=end.model, usage=end.usage, cost_usd=cost, latency_ms=end.latency_ms,
                           usage_log_id=entry.id)

    def _check_budget(self, template: PromptTemplate, operation: str, research_session_id: int | None) -> None:
        settings = self._settings
        if settings.ai_daily_token_limit is None and settings.ai_daily_cost_limit_usd is None:
            return
        tokens, cost = _today_usage()
        message = None
        if settings.ai_daily_token_limit is not None and tokens >= settings.ai_daily_token_limit:
            message = (f"Today's AI usage limit has been reached ({tokens:,} of {settings.ai_daily_token_limit:,} "
                       "tokens). It resets at 00:00 UTC; an admin can raise AI_DAILY_TOKEN_LIMIT.")
        elif settings.ai_daily_cost_limit_usd is not None and cost >= settings.ai_daily_cost_limit_usd:
            message = (f"Today's AI spending limit has been reached (${cost:.4f} of "
                       f"${settings.ai_daily_cost_limit_usd:.2f}). It resets at 00:00 UTC; an admin can raise "
                       "AI_DAILY_COST_LIMIT_USD.")
        if message:
            self._record(AIUsageLog(operation=operation, provider=getattr(self._client, "provider", settings.provider.key),
                                    model=settings.ai_model or "", prompt_name=template.name,
                                    prompt_version=template.version, prompt_hash=template.content_hash,
                                    status=AIRunStatus.FAILED, error_type="AIBudgetExceededError",
                                    research_session_id=research_session_id))
            raise AIBudgetExceededError(message)

    @staticmethod
    def _record(entry: AIUsageLog) -> AIUsageLog:
        with session_scope() as session:
            return repo.add(session, entry)


@requires("settings.manage")
def check_connection(service: LLMService | None = None) -> AIRun:
    """Run the health-check prompt. Raises an AIError subclass on failure."""
    return (service or LLMService()).run(HEALTH_CHECK, operation="connection_test")


def _today_usage() -> tuple[int, float]:
    """(tokens, cost_usd) used since 00:00 UTC today. Internal: used by the spend cap."""
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with session_scope() as session:
        return repo.usage_since(session, start)


@requires("system.view")
def today_usage() -> tuple[int, float]:
    return _today_usage()


@dataclass(frozen=True)
class AIStatus:
    state: str  # "available" | "limit_reached" | "not_configured"
    message: str


def ai_status(settings: Settings | None = None) -> AIStatus:
    """What any signed-in person may know about AI: whether it is usable right now.

    Deliberately reveals no provider, model, key, usage numbers or limits.
    """
    settings = settings or get_settings()
    if not settings.ai_ready:
        return AIStatus("not_configured", "AI assistance is not set up for this workspace. Ask an admin.")
    tokens, cost = _today_usage()
    if (settings.ai_daily_token_limit is not None and tokens >= settings.ai_daily_token_limit) or (
            settings.ai_daily_cost_limit_usd is not None and cost >= settings.ai_daily_cost_limit_usd):
        return AIStatus("limit_reached", "Today's AI limit has been reached. It resets at 00:00 UTC.")
    return AIStatus("available", "AI assistance is available.")


@requires("system.view")
def usage_summary() -> UsageSummary:
    with session_scope() as session:
        return UsageSummary(**repo.summary(session))


@requires("system.view")
def recent_usage(limit: int = 20) -> list[UsageLogView]:
    with session_scope() as session:
        return [
            UsageLogView(
                e.created_at, e.operation, e.model, f"{e.prompt_name} v{e.prompt_version}",
                e.status, e.error_type, e.input_tokens, e.output_tokens, e.cost_usd, e.latency_ms,
            )
            for e in repo.recent(session, limit)
        ]
