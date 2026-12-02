"""Provider-neutral boundary for language-model calls.

Services depend on the ``LLMClient`` protocol, never on a vendor SDK, so the
provider can be swapped or stubbed in tests.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None


@dataclass(frozen=True)
class LLMResult(Generic[T]):
    output: T
    model: str
    response_id: str | None
    usage: LLMUsage
    latency_ms: int


@dataclass(frozen=True)
class ToolSpec:
    """A function the model may call. ``parameters`` is a strict JSON schema."""

    name: str
    description: str
    parameters: dict


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: str  # raw JSON text from the model; validated by the agent runtime


@dataclass(frozen=True)
class ToolTurn:
    """One model turn in a tool-calling conversation.

    ``items`` are the provider's output items (function calls, reasoning) to append to
    the conversation before the tool results, so the next turn has full context.
    """

    tool_calls: tuple[ToolCall, ...]
    text: str | None
    items: tuple[dict, ...]
    model: str
    response_id: str | None
    usage: LLMUsage
    latency_ms: int


@dataclass(frozen=True)
class StreamEnd:
    """The last item of a text stream: what the call used, once the provider reports it."""

    model: str
    response_id: str | None
    usage: LLMUsage
    latency_ms: int


def tool_result_item(call_id: str, output: str) -> dict:
    """The conversation item that returns a tool's result to the model."""
    return {"type": "function_call_output", "call_id": call_id, "output": output}


def user_item(text: str) -> dict:
    return {"role": "user", "content": text}


class LLMClient(Protocol):
    provider: str

    def generate_with_tools(
        self,
        *,
        model: str,
        instructions: str,
        input_items: list[dict],
        tools: list[ToolSpec],
        max_output_tokens: int | None = None,
    ) -> ToolTurn:
        """One turn of a tool-calling conversation. Raises an ``AIError`` subclass on failure."""
        ...

    def stream_text(
        self,
        *,
        model: str,
        instructions: str,
        input_items: list[dict],
        max_output_tokens: int | None = None,
    ) -> Iterator[str | StreamEnd]:
        """Plain-text answer, yielded as text deltas, then one ``StreamEnd``.

        Raises an ``AIError`` subclass on failure (possibly after some text was yielded).
        """
        ...

    def generate_structured(
        self,
        *,
        model: str,
        instructions: str,
        input_text: str,
        schema: type[T],
        max_output_tokens: int | None = None,
    ) -> LLMResult[T]:
        """Return output validated against ``schema``.

        Raises an ``AIError`` subclass on any failure; never returns unvalidated output.
        """
        ...
