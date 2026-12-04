"""Application-facing AI service.

All model calls in Research Room go through ``LLMService.run``. It renders a
versioned prompt, calls the configured ``LLMClient``, validates structured
output, and records one ``ai_usage_logs`` row per call — including failures.

AI output returned from here is unreviewed model output. Callers must store it
as AI-generated and must never treat it as evidence or as a verified fact.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Generic, TypeVar

from pydantic import BaseModel

from config import AIProvider, Settings, get_settings
from core.database import session_scope
from core.enums import AIRunStatus
from core.exceptions import (
    AIBudgetExceededError,
    AIConfigurationError,
    AIError,
    AIRateLimitError,
    AIRefusalError,
    AIResponseError,
    AIServiceError,
)
from core.logging_config import get_logger
from core.models import AIUsageLog
from core.access import current_actor, requires
from integrations.llm import LLMClient, LLMUsage, StreamEnd, ToolSpec, ToolTurn, user_item
from prompts import HEALTH_CHECK, PromptTemplate
from repositories import ai_usage_repository as repo
from services import budget_service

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


def _schema_chars(template: PromptTemplate) -> int:
    """Characters of the output schema sent with a structured call (part of its input)."""
    schema = getattr(template, "output_schema", None)
    return len(json.dumps(schema.model_json_schema())) if schema is not None else 0


def route_prices(settings: Settings, primary: bool) -> tuple[float, float] | None:
    """(input, output) USD per million tokens for the main or backup provider (SR-07).

    A provider's own prices when both are set; otherwise the highest configured prices, so a
    call is never counted as free while the daily cost cap is in force. None when no prices are
    configured at all (cost unknown; the token cap still applies)."""
    main = (settings.ai_input_cost_per_million, settings.ai_output_cost_per_million)
    backup = (settings.ai_fallback_input_cost_per_million, settings.ai_fallback_output_cost_per_million)
    own = main if primary else backup
    if None not in own:
        return own  # type: ignore[return-value]
    known = [p for p in (main, backup) if None not in p]
    if not known:
        return None
    return max(p[0] for p in known), max(p[1] for p in known)


def build_client(provider: AIProvider, api_key: str | None, settings: Settings) -> LLMClient:
    """The SDK client for ``provider``: Chat Completions or the Responses API."""
    if provider.api == "chat":
        from integrations.chat_client import ChatCompletionsClient as client_class
    else:
        from integrations.openai_client import OpenAIClient as client_class

    return client_class(
        api_key,
        provider=provider.key,
        base_url=provider.base_url,
        timeout_seconds=settings.ai_timeout_seconds,
        max_retries=settings.ai_max_retries,
    )


def build_default_client(settings: Settings | None = None) -> LLMClient:
    settings = settings or get_settings()
    if not settings.ai_ready:
        provider = settings.provider
        raise AIConfigurationError(f"{provider.api_key_env} and {provider.model_env} must both be set")
    return build_client(settings.provider, settings.ai_api_key, settings)


def build_fallback_client(settings: Settings) -> LLMClient | None:
    """The backup provider's client, or None when ``AI_FALLBACK_PROVIDER`` is not set."""
    if settings.fallback is None:
        return None
    return build_client(settings.fallback, settings.ai_fallback_api_key, settings)


# --- Automatic fallback -------------------------------------------------------------------
# When a provider is rate-limited or unavailable, the same call is repeated on the other one.
# Other failures (refusals, invalid output, a wrong key or model, the daily budget) are not
# retried elsewhere: another provider would not fix them, and switching would hide them.
FALLBACK_ERRORS = (AIRateLimitError, AIServiceError)

# Providers that failed that way are tried last until their cooldown ends, so later calls
# don't wait on a busy provider. Shared by every LLMService in the process.
_cooldown_until: dict[str, float] = {}
_cooldown_lock = threading.Lock()


def _cooling(provider: str) -> bool:
    with _cooldown_lock:
        return _cooldown_until.get(provider, 0.0) > time.monotonic()


def _cool(provider: str, seconds: float) -> None:
    with _cooldown_lock:
        _cooldown_until[provider] = time.monotonic() + seconds


def reset_fallback_state() -> None:
    """Forget every cooldown (tests, and after a configuration change)."""
    with _cooldown_lock:
        _cooldown_until.clear()


@dataclass(frozen=True)
class _Route:
    client: LLMClient
    model: str
    primary: bool


class LLMService:
    def __init__(self, client: LLMClient | None = None, settings: Settings | None = None,
                 fallback: LLMClient | None = None) -> None:
        """``client``/``fallback`` are injected by tests. When ``client`` is injected, a backup is
        used only if ``fallback`` is injected too (never one built from the environment)."""
        self._settings = settings or get_settings()
        self._client = client
        self._fallback = fallback
        self._build_fallback = client is None

    @property
    def client(self) -> LLMClient:
        if self._client is None:
            self._client = build_default_client(self._settings)
        return self._client

    @property
    def fallback_client(self) -> LLMClient | None:
        if self._fallback is None and self._build_fallback:
            self._fallback = build_fallback_client(self._settings)
            self._build_fallback = False
        return self._fallback

    def _routes(self) -> list[_Route]:
        """Providers to try, in order: the main one first unless it is cooling down."""
        main = _Route(self.client, self._settings.ai_model or "", True)
        backup_client = self.fallback_client
        if backup_client is None:
            return [main]
        backup = _Route(backup_client, self._settings.ai_fallback_model or "", False)
        return [backup, main] if _cooling(main.client.provider) else [main, backup]

    def _call(self, kind: str, template: PromptTemplate, operation: str, research_session_id: int | None,
              invoke, estimate: int):
        """Run ``invoke(client, model)`` on each route until one succeeds; log every attempt.

        Each attempt first reserves ``estimate`` tokens against the daily budget (a fallback
        attempt reserves again), and the reservation is released in the transaction that
        records the attempt. Returns ``(result, cost, usage_log)``. ``result`` has ``usage``,
        ``model``, ``response_id`` and ``latency_ms``.
        """
        routes = self._routes()
        for i, route in enumerate(routes):
            base = self._base(route, template, operation, research_session_id)
            reservation = self._reserve(template, operation, research_session_id, estimate, route)
            try:
                result = invoke(route.client, route.model)
            except AIError as exc:
                self._failed(kind, base, exc, reservation)
                if i + 1 < len(routes) and isinstance(exc, FALLBACK_ERRORS):
                    self._switch(route, routes[i + 1], operation, exc)
                    continue
                raise
            except BaseException:
                budget_service.release_now(reservation)
                raise
            cost = self._cost(result.usage, route)
            self._warn_if_over(result.usage, estimate, operation)
            entry = self._record(AIUsageLog(
                **{**base, "model": result.model}, status=AIRunStatus.SUCCEEDED, response_id=result.response_id,
                input_tokens=result.usage.input_tokens, output_tokens=result.usage.output_tokens,
                total_tokens=result.usage.total_tokens, cost_usd=cost, latency_ms=result.latency_ms,
                budget_borrowed=reservation.borrowed or None,
            ), reservation)
            log.info("AI %s ok: operation=%s provider=%s prompt=%s v%s tokens=%s/%s latency=%sms",
                     kind, operation, route.client.provider, template.name, template.version,
                     result.usage.input_tokens, result.usage.output_tokens, result.latency_ms)
            return result, cost, entry
        raise AssertionError("unreachable: the last route either returns or raises")

    def _base(self, route: _Route, template: PromptTemplate, operation: str, research_session_id: int | None) -> dict:
        actor = current_actor()
        return dict(operation=operation, provider=route.client.provider, model=route.model,
                    prompt_name=template.name, prompt_version=template.version,
                    prompt_hash=template.content_hash, research_session_id=research_session_id,
                    actor_id=actor.user_id if actor else None)

    def _failed(self, kind: str, base: dict, exc: AIError, reservation=None) -> None:
        status = AIRunStatus.REFUSED if isinstance(exc, AIRefusalError) else AIRunStatus.FAILED
        self._record(AIUsageLog(**base, status=status, error_type=exc.__class__.__name__), reservation)
        log.warning("AI %s failed: operation=%s provider=%s prompt=%s v%s error=%s", kind, base["operation"],
                    base["provider"], base["prompt_name"], base["prompt_version"], exc.__class__.__name__)

    def _switch(self, failed: _Route, nxt: _Route, operation: str, exc: AIError) -> None:
        _cool(failed.client.provider, self._settings.ai_fallback_cooldown_seconds)
        log.warning("AI fallback: operation=%s %s -> %s after %s", operation, failed.client.provider,
                    nxt.client.provider, exc.__class__.__name__)

    def _cost(self, usage: LLMUsage, route: _Route) -> float | None:
        """The call's cost at its provider's prices (see ``route_prices``)."""
        prices = route_prices(self._settings, route.primary)
        if prices is None or usage.input_tokens is None or usage.output_tokens is None:
            return None
        return round(usage.input_tokens / 1_000_000 * prices[0] + usage.output_tokens / 1_000_000 * prices[1], 8)

    def _require_model(self) -> None:
        if not self._settings.ai_model:
            raise AIConfigurationError(f"{self._settings.provider.model_env} is not set")

    @staticmethod
    def estimate_run(template: PromptTemplate, **variables: str) -> int:
        """The tokens ``run`` reserves for this call: its largest possible usage."""
        rendered = template.render(**variables)
        return budget_service.estimate_tokens(
            len(rendered.instructions) + len(rendered.input_text) + _schema_chars(template), template.max_output_tokens)

    def run(
        self,
        template: PromptTemplate,
        *,
        operation: str,
        research_session_id: int | None = None,
        **variables: str,
    ) -> AIRun:
        self._require_model()
        rendered = template.render(**variables)
        estimate = self.estimate_run(template, **variables)
        result, cost, entry = self._call(
            "call", template, operation, research_session_id,
            lambda client, model: client.generate_structured(
                model=model, instructions=rendered.instructions, input_text=rendered.input_text,
                schema=template.output_schema, max_output_tokens=template.max_output_tokens), estimate)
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
        """One agent turn: same budget check, usage logging and fallback as ``run``.

        ``template`` supplies the agent's versioned instructions; the conversation so far
        is ``input_items``. Returns the model's tool calls (or text) plus the usage log id.
        Either provider can continue a conversation the other started.
        """
        self._require_model()
        estimate = budget_service.estimate_tokens(
            len(template.instructions) + len(json.dumps(input_items, default=str))
            + len(json.dumps([t.__dict__ for t in tools], default=str)), template.max_output_tokens)
        turn, cost, entry = self._call(
            "tool step", template, operation, research_session_id,
            lambda client, model: client.generate_with_tools(
                model=model, instructions=template.instructions, input_items=input_items, tools=tools,
                max_output_tokens=template.max_output_tokens), estimate)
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

        Same budget check and usage logging as ``run``: one ``ai_usage_logs`` row per attempt,
        written when the stream ends or fails. It falls back to the backup provider only if no
        text has been sent yet, so a reader never sees two answers joined together. The text is
        unreviewed model output; callers must check it before showing or storing it (the
        Copilot drops uncited sentences).
        """
        self._require_model()
        rendered = template.render(**variables)
        estimate = budget_service.estimate_tokens(len(rendered.instructions) + len(rendered.input_text),
                                                  template.max_output_tokens)
        routes = self._routes()
        for i, route in enumerate(routes):
            base = self._base(route, template, operation, research_session_id)
            reservation = self._reserve(template, operation, research_session_id, estimate, route)
            end: StreamEnd | None = None
            sent = False
            try:
                for item in route.client.stream_text(model=route.model, instructions=rendered.instructions,
                                                     input_items=[user_item(rendered.input_text)],
                                                     max_output_tokens=template.max_output_tokens):
                    if isinstance(item, StreamEnd):
                        end = item
                    else:
                        sent = True
                        yield item
                if end is None:
                    raise AIResponseError("The stream ended without a final response")
            except AIError as exc:
                self._failed("stream", base, exc, reservation)
                if not sent and i + 1 < len(routes) and isinstance(exc, FALLBACK_ERRORS):
                    self._switch(route, routes[i + 1], operation, exc)
                    continue
                raise
            except BaseException:  # includes the reader going away (GeneratorExit)
                budget_service.release_now(reservation)
                raise
            cost = self._cost(end.usage, route)
            self._warn_if_over(end.usage, estimate, operation)
            entry = self._record(AIUsageLog(
                **{**base, "model": end.model}, status=AIRunStatus.SUCCEEDED, response_id=end.response_id,
                input_tokens=end.usage.input_tokens, output_tokens=end.usage.output_tokens,
                total_tokens=end.usage.total_tokens, cost_usd=cost, latency_ms=end.latency_ms,
                budget_borrowed=reservation.borrowed or None,
            ), reservation)
            log.info("AI stream ok: operation=%s provider=%s prompt=%s v%s tokens=%s/%s latency=%sms",
                     operation, route.client.provider, template.name, template.version,
                     end.usage.input_tokens, end.usage.output_tokens, end.latency_ms)
            yield StreamedText(model=end.model, usage=end.usage, cost_usd=cost, latency_ms=end.latency_ms,
                               usage_log_id=entry.id)
            return

    def _reserve(self, template: PromptTemplate, operation: str, research_session_id: int | None,
                 estimate: int, route: _Route):
        """Reserve this attempt's largest possible usage, or refuse (logged) with a clear message."""
        prices = route_prices(self._settings, route.primary)
        cost = None if prices is None else round(estimate / 1_000_000 * max(prices), 8)
        actor = current_actor()
        try:
            return budget_service.reserve(self._settings, tokens=estimate, cost_usd=cost,
                                          actor_id=actor.user_id if actor else None)
        except budget_service.BudgetRefused as exc:
            self._record(AIUsageLog(**self._base(route, template, operation, research_session_id),
                                    status=AIRunStatus.FAILED, error_type="AIBudgetExceededError"))
            raise AIBudgetExceededError(exc.user_message) from None

    @staticmethod
    def _warn_if_over(usage: LLMUsage, estimate: int, operation: str) -> None:
        if usage.total_tokens is not None and usage.total_tokens > estimate:
            log.warning("AI usage above its reservation: operation=%s used=%s reserved=%s",
                        operation, usage.total_tokens, estimate)

    @staticmethod
    def _record(entry: AIUsageLog, reservation=None) -> AIUsageLog:
        """Write a usage row and release its reservation in the same transaction."""
        with session_scope() as session:
            budget_service.release(session, reservation)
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
