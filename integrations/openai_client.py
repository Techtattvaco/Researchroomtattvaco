"""``LLMClient`` for OpenAI and OpenAI-compatible endpoints (e.g. Groq), using the
Responses API with strict structured outputs.

Compatible providers are selected with ``base_url``; the request shape, parsing
and error handling are identical.

Retry policy: the OpenAI SDK retries connection errors, timeouts, 408, 409, 429
and 5xx responses with exponential backoff, up to ``max_retries`` times. This
module configures that policy and translates SDK errors into Research Room's
AIError hierarchy. It never logs prompts, outputs or the API key.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TypeVar

import openai
from pydantic import BaseModel, ValidationError

from core.exceptions import (
    AIAuthenticationError,
    AIConfigurationError,
    AIRateLimitError,
    AIRefusalError,
    AIResponseError,
    AIServiceError,
)
from integrations.llm import LLMResult, LLMUsage, StreamEnd, ToolCall, ToolSpec, ToolTurn

T = TypeVar("T", bound=BaseModel)


class OpenAIClient:
    def _parse_with_generation_retry(self, model, instructions, input_text, schema, kwargs):
        attempt = 0
        while True:
            try:
                return self._client.responses.parse(
                    model=model,
                    instructions=instructions,
                    input=input_text,
                    text_format=schema,
                    store=False,  # do not retain research prompts on the provider side
                    **kwargs,
                )
            except openai.BadRequestError as exc:
                if attempt < GENERATION_RETRIES and _is_generation_failure(exc):
                    attempt += 1
                    continue
                raise

    def __init__(
        self,
        api_key: str,
        *,
        provider: str = "openai",
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        http_client=None,
    ) -> None:
        """``http_client`` is passed through to the SDK (tests inject a mock transport)."""
        if not api_key:
            raise AIConfigurationError(f"API key for provider {provider!r} is not set")
        self.provider = provider
        self._client = openai.OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_seconds,
            max_retries=max_retries,
            http_client=http_client,
        )

    def generate_structured(
        self,
        *,
        model: str,
        instructions: str,
        input_text: str,
        schema: type[T],
        max_output_tokens: int | None = None,
    ) -> LLMResult[T]:
        if not model:
            raise AIConfigurationError("No model configured")

        kwargs = {}
        if max_output_tokens is not None:
            kwargs["max_output_tokens"] = max_output_tokens

        started = time.perf_counter()
        with _translate_errors():
            response = self._parse_with_generation_retry(model, instructions, input_text, schema, kwargs)
        latency_ms = int((time.perf_counter() - started) * 1000)

        if getattr(response, "status", None) == "incomplete":
            raise AIResponseError("Response was incomplete")

        parsed = response.output_parsed
        if parsed is None:
            if _has_refusal(response):
                raise AIRefusalError("Model refused the request")
            raise AIResponseError("No structured output in response")

        usage = response.usage
        return LLMResult(
            output=parsed,
            model=response.model or model,
            response_id=response.id,
            usage=LLMUsage(
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
                total_tokens=getattr(usage, "total_tokens", None),
            ),
            latency_ms=latency_ms,
        )


    def generate_with_tools(
        self,
        *,
        model: str,
        instructions: str,
        input_items: list[dict],
        tools: list[ToolSpec],
        max_output_tokens: int | None = None,
    ) -> ToolTurn:
        """One Responses API turn with strict function tools.

        Verified live against Groq ``openai/gpt-oss-120b`` on 2026-12-02 (6/6 multi-step
        runs correct). Groq rejects tools combined with a JSON output format, so agents
        end by calling a ``finish`` tool whose arguments are the validated report.
        """
        if not model:
            raise AIConfigurationError("No model configured")
        kwargs = {}
        if max_output_tokens is not None:
            kwargs["max_output_tokens"] = max_output_tokens
        tool_defs = [{"type": "function", "name": t.name, "description": t.description,
                      "parameters": t.parameters, "strict": True} for t in tools]
        started = time.perf_counter()
        with _translate_errors():
            attempt = 0
            while True:
                try:
                    response = self._client.responses.create(
                        model=model, instructions=instructions, input=[_responses_item(i) for i in input_items],
                        tools=tool_defs, store=False, **kwargs,
                    )
                    break
                except openai.BadRequestError as exc:
                    # Groq rejects a turn whose tool call the model got malformed (code tool_use_failed);
                    # a re-sample usually succeeds, as with structured output.
                    if attempt < GENERATION_RETRIES and _is_tool_call_failure(exc):
                        attempt += 1
                        continue
                    raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        if getattr(response, "status", None) == "incomplete":
            raise AIResponseError("Response was incomplete")
        if _has_refusal(response):
            raise AIRefusalError("Model refused the request")

        calls, items = [], []
        for item in response.output or []:
            if item.type == "function_call":
                calls.append(ToolCall(call_id=item.call_id, name=item.name, arguments=item.arguments or "{}"))
            if item.type in ("function_call", "reasoning"):
                items.append(item.model_dump(exclude_none=True))
        usage = response.usage
        return ToolTurn(
            tool_calls=tuple(calls),
            text=(response.output_text or None) if not calls else None,
            items=tuple(items),
            model=response.model or model,
            response_id=response.id,
            usage=LLMUsage(
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
                total_tokens=getattr(usage, "total_tokens", None),
            ),
            latency_ms=latency_ms,
        )

    def stream_text(
        self,
        *,
        model: str,
        instructions: str,
        input_items: list[dict],
        max_output_tokens: int | None = None,
    ) -> Iterator[str | StreamEnd]:
        """A streamed plain-text Responses API answer: text deltas, then a ``StreamEnd``.

        Verified live against Groq ``openai/gpt-oss-120b`` on 2026-12-02: reasoning deltas
        arrive first (not yielded), then ``response.output_text.delta`` events, then
        ``response.completed`` with the usage.
        """
        if not model:
            raise AIConfigurationError("No model configured")
        kwargs = {}
        if max_output_tokens is not None:
            kwargs["max_output_tokens"] = max_output_tokens
        started = time.perf_counter()
        final = None
        with _translate_errors():
            stream = self._client.responses.create(
                model=model, instructions=instructions, input=input_items, stream=True, store=False, **kwargs,
            )
            for event in stream:
                kind = getattr(event, "type", "")
                if kind == "response.output_text.delta":
                    if event.delta:
                        yield event.delta
                elif kind == "response.completed":
                    final = event.response
                elif kind == "response.incomplete":
                    raise AIResponseError("Response was incomplete")
                elif kind in ("response.failed", "error"):
                    raise AIServiceError("The provider reported an error while streaming")
        if final is None:
            raise AIResponseError("The stream ended before the response completed")
        if _has_refusal(final):
            raise AIRefusalError("Model refused the request")
        usage = final.usage
        yield StreamEnd(
            model=final.model or model,
            response_id=final.id,
            usage=LLMUsage(
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
                total_tokens=getattr(usage, "total_tokens", None),
            ),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


@contextmanager
def _translate_errors():
    """Map SDK exceptions to Research Room's AIError hierarchy (never leaks prompts or keys)."""
    try:
        yield
    except openai.AuthenticationError as exc:
        raise AIAuthenticationError("Authentication failed") from exc
    except (openai.PermissionDeniedError, openai.NotFoundError) as exc:
        raise AIAuthenticationError(f"Model or resource not available: HTTP {exc.status_code}") from exc
    except openai.RateLimitError as exc:
        raise AIRateLimitError("Rate limit or quota exceeded") from exc
    except openai.BadRequestError as exc:
        if "max completion tokens" in str(getattr(exc, "message", "")).lower():
            raise AIResponseError("Output exceeded the model's length limit before completion") from exc
        raise AIResponseError(f"Request rejected by provider: HTTP {exc.status_code}") from exc
    except openai.LengthFinishReasonError as exc:
        raise AIResponseError("Output was truncated before completion") from exc
    except openai.ContentFilterFinishReasonError as exc:
        raise AIRefusalError("Output was blocked by the provider's content filter") from exc
    except (openai.APIConnectionError, openai.InternalServerError, openai.APIStatusError) as exc:
        raise AIServiceError(f"Provider error: {exc.__class__.__name__}") from exc
    except ValidationError as exc:
        raise AIResponseError("Output did not match the expected schema") from exc
    except openai.APIResponseValidationError as exc:
        raise AIResponseError("Provider response was malformed") from exc


# Some compatible providers (Groq) return HTTP 400 with this code when the model's
# structured output failed server-side validation. It is transient (a re-sample
# usually succeeds), unlike other 400s, so it gets a bounded retry.
GENERATION_RETRY_CODES = {"json_validate_failed"}
GENERATION_RETRIES = 1


TOOL_CALL_RETRY_CODES = {"tool_use_failed"}


def _is_tool_call_failure(exc: Exception) -> bool:
    message = str(getattr(exc, "message", "")).lower()
    return isinstance(exc, openai.BadRequestError) and (
        getattr(exc, "code", None) in TOOL_CALL_RETRY_CODES
        or "failed to call a function" in message or "tool call validation failed" in message
    )


def _is_generation_failure(exc: Exception) -> bool:
    return isinstance(exc, openai.BadRequestError) and (
        getattr(exc, "code", None) in GENERATION_RETRY_CODES
        or "failed to generate json" in str(getattr(exc, "message", "")).lower()
    )


def _responses_item(item: dict) -> dict:
    """Drop fields another provider added to history (Gemini's ``extra_content`` thought
    signature, when a run moved here from Google) that the Responses API doesn't define."""
    return {k: v for k, v in item.items() if k != "extra_content"} if "extra_content" in item else item


def _has_refusal(response) -> bool:
    for item in response.output or []:
        for content in getattr(item, "content", None) or []:
            if getattr(content, "type", None) == "refusal":
                return True
    return False
