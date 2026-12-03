"""``LLMClient`` for OpenAI-compatible endpoints that only offer Chat Completions
(Google AI Studio: its endpoint returns 404 for the Responses API).

The rest of Research Room speaks the Responses API's conversation format (user messages,
``function_call`` and ``function_call_output`` items). This client translates that history
into Chat Completions messages, and returns its own tool calls as ``function_call`` items,
so the agent runtime and services don't change.

Gemini attaches a thought signature to tool calls (``extra_content``) and requires it back
on the next turn; it is kept on the ``function_call`` item and sent back unchanged. Tool calls
made by another provider (a run that fell back to Groq, then returned) have no signature, and
Gemini rejects them (HTTP 400, verified 2026-12-03); they get Google's documented placeholder.

Retries and error mapping are shared with ``openai_client``. It never logs prompts,
outputs or the API key.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import TypeVar

import openai
from pydantic import BaseModel

from core.exceptions import AIConfigurationError, AIRefusalError, AIResponseError
from integrations.llm import LLMResult, LLMUsage, StreamEnd, ToolCall, ToolSpec, ToolTurn
from integrations.openai_client import GENERATION_RETRIES, _is_generation_failure, _translate_errors

T = TypeVar("T", bound=BaseModel)

# Google's placeholder for tool calls that did not come from Gemini (for example from Groq).
GEMINI_UNSIGNED_CALL = {"google": {"thought_signature": "skip_thought_signature_validator"}}


class ChatCompletionsClient:
    def __init__(
        self,
        api_key: str,
        *,
        provider: str = "google",
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        http_client=None,
    ) -> None:
        """``http_client`` is passed through to the SDK (tests inject a mock transport)."""
        if not api_key:
            raise AIConfigurationError(f"API key for provider {provider!r} is not set")
        self.provider = provider
        self._unsigned_call = GEMINI_UNSIGNED_CALL if provider == "google" else None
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
        messages = to_messages(instructions, [{"role": "user", "content": input_text}])
        started = time.perf_counter()
        attempt = 0
        with _translate_errors():
            while True:
                try:
                    response = self._client.chat.completions.parse(
                        model=model, messages=messages, response_format=schema, **_limit(max_output_tokens),
                    )
                    break
                except openai.BadRequestError as exc:
                    if attempt < GENERATION_RETRIES and _is_generation_failure(exc):
                        attempt += 1
                        continue
                    raise
        latency_ms = int((time.perf_counter() - started) * 1000)

        message = _first_message(response)
        if getattr(message, "refusal", None):
            raise AIRefusalError("Model refused the request")
        if message.parsed is None:
            raise AIResponseError("No structured output in response")
        return LLMResult(output=message.parsed, model=response.model or model, response_id=response.id,
                         usage=usage_of(response.usage), latency_ms=latency_ms)

    def generate_with_tools(
        self,
        *,
        model: str,
        instructions: str,
        input_items: list[dict],
        tools: list[ToolSpec],
        max_output_tokens: int | None = None,
    ) -> ToolTurn:
        """One Chat Completions turn with strict function tools.

        Verified live against Google AI Studio ``gemini-flash-lite-latest`` on 2026-12-03:
        the Scout searched over two turns, read the results and called ``finish``.
        """
        if not model:
            raise AIConfigurationError("No model configured")
        tool_defs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                        "parameters": t.parameters, "strict": True}} for t in tools]
        started = time.perf_counter()
        with _translate_errors():
            response = self._client.chat.completions.create(
                model=model, messages=to_messages(instructions, input_items, self._unsigned_call), tools=tool_defs,
                **_limit(max_output_tokens),
            )
        latency_ms = int((time.perf_counter() - started) * 1000)

        choice = response.choices[0] if response.choices else None
        if choice is None:
            raise AIResponseError("No answer in response")
        _check_finish(choice.finish_reason)
        message = choice.message
        if getattr(message, "refusal", None):
            raise AIRefusalError("Model refused the request")

        calls, items = [], []
        for tc in message.tool_calls or []:
            fn = getattr(tc, "function", None)
            if fn is None:
                continue
            calls.append(ToolCall(call_id=tc.id, name=fn.name, arguments=fn.arguments or "{}"))
            item = {"type": "function_call", "call_id": tc.id, "name": fn.name, "arguments": fn.arguments or "{}"}
            extra = (tc.model_extra or {}).get("extra_content")
            if extra:
                item["extra_content"] = extra
            items.append(item)
        return ToolTurn(
            tool_calls=tuple(calls),
            text=(message.content or None) if not calls else None,
            items=tuple(items),
            model=response.model or model,
            response_id=response.id,
            usage=usage_of(response.usage),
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
        """A streamed plain-text answer: text deltas, then a ``StreamEnd`` with the usage."""
        if not model:
            raise AIConfigurationError("No model configured")
        started = time.perf_counter()
        usage = response_id = served = None
        finished = False
        with _translate_errors():
            stream = self._client.chat.completions.create(
                model=model, messages=to_messages(instructions, input_items, self._unsigned_call), stream=True,
                stream_options={"include_usage": True}, **_limit(max_output_tokens),
            )
            for chunk in stream:
                response_id = response_id or getattr(chunk, "id", None)
                served = served or getattr(chunk, "model", None)
                if getattr(chunk, "usage", None):
                    usage = chunk.usage
                for choice in chunk.choices or []:
                    delta = choice.delta
                    if getattr(delta, "refusal", None):
                        raise AIRefusalError("Model refused the request")
                    if delta.content:
                        yield delta.content
                    if choice.finish_reason:
                        _check_finish(choice.finish_reason)
                        finished = True
        if not finished:
            raise AIResponseError("The stream ended before the response completed")
        yield StreamEnd(model=served or model, response_id=response_id, usage=usage_of(usage),
                        latency_ms=int((time.perf_counter() - started) * 1000))


def to_messages(instructions: str, items: list[dict], unsigned_call: dict | None = None) -> list[dict]:
    """Translate Responses-format conversation items into Chat Completions messages.

    Consecutive ``function_call`` items become one assistant message with ``tool_calls``;
    ``function_call_output`` items become ``tool`` messages. Items that only mean something
    to the Responses API (for example ``reasoning``) are dropped. ``unsigned_call`` is the
    ``extra_content`` given to tool calls that arrive without one.
    """
    messages: list[dict] = [{"role": "system", "content": instructions}]
    assistant: dict | None = None
    for item in items:
        kind = item.get("type")
        if kind == "function_call":
            call = {"id": item["call_id"], "type": "function",
                    "function": {"name": item["name"], "arguments": item.get("arguments") or "{}"}}
            extra = item.get("extra_content") or unsigned_call
            if extra:
                call["extra_content"] = extra
            if assistant is None:
                assistant = {"role": "assistant", "content": "", "tool_calls": []}
                messages.append(assistant)
            assistant["tool_calls"].append(call)
            continue
        assistant = None
        if kind == "function_call_output":
            messages.append({"role": "tool", "tool_call_id": item["call_id"], "content": item["output"]})
        elif kind in (None, "message") and item.get("role") in ("user", "assistant", "system"):
            messages.append({"role": item["role"], "content": item.get("content") or ""})
    return messages


def usage_of(usage) -> LLMUsage:
    """Token usage. Gemini bills its thinking tokens as output but reports them only in the
    total, so output is taken as total minus input when the total is larger. That keeps the
    daily budget and cost honest."""
    if usage is None:
        return LLMUsage(None, None, None)
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    total = getattr(usage, "total_tokens", None)
    if prompt is not None and total is not None and total > prompt + (completion or 0):
        completion = total - prompt
    return LLMUsage(prompt, completion, total)


def _limit(max_output_tokens: int | None) -> dict:
    return {} if max_output_tokens is None else {"max_tokens": max_output_tokens}


def _first_message(response):
    if not response.choices:
        raise AIResponseError("No answer in response")
    return response.choices[0].message


def _check_finish(reason: str | None) -> None:
    if reason == "length":
        raise AIResponseError("Output was truncated before completion")
    if reason == "content_filter":
        raise AIRefusalError("Output was blocked by the provider's content filter")
