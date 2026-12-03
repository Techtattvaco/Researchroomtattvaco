"""ChatCompletionsClient (Google AI Studio) against the real OpenAI SDK with a mocked
HTTP transport. No network calls are made.

These tests check request construction, the translation of the Responses-format
conversation into Chat Completions messages (including Gemini's thought signatures),
usage accounting, and error mapping. They do NOT prove compatibility with the live API.
"""

import json

import httpx2 as httpx
import pytest
from pydantic import BaseModel

from core.exceptions import (
    AIAuthenticationError,
    AIConfigurationError,
    AIRateLimitError,
    AIRefusalError,
    AIResponseError,
    AIServiceError,
)
from integrations.chat_client import ChatCompletionsClient, to_messages, usage_of
from integrations.llm import StreamEnd, ToolSpec, tool_result_item, user_item
from prompts.health_check import HealthCheckOutput

BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"
FAST_RETRY = {"retry-after-ms": "0"}
SIGNATURE = {"google": {"thought_signature": "sig-abc"}}
SEARCH = ToolSpec("search_sources", "Search the catalogue.", {
    "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
    "additionalProperties": False})


class Plan(BaseModel):
    questions: list[str]


def completion(message: dict, finish: str = "stop", usage: dict | None = None) -> dict:
    return {
        "id": "chatcmpl-test", "object": "chat.completion", "created": 1700000000, "model": "served-model",
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", **message}}],
        "usage": usage or {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27},
    }


def make_client(handler, max_retries: int = 2) -> ChatCompletionsClient:
    return ChatCompletionsClient("gemini-test-secret", base_url=BASE, max_retries=max_retries,
                                 http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def structured(client, schema=HealthCheckOutput, **kw):
    return client.generate_structured(model="gemini-x", instructions="Be careful.", input_text="Question?",
                                      schema=schema, **kw)


# --- structured output ----------------------------------------------------------------

def test_structured_output_parsed_and_request_shape():
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(200, json=completion({"content": '{"status": "ok"}'}))

    result = structured(make_client(handler), max_output_tokens=500)
    assert result.output == HealthCheckOutput(status="ok")
    assert (result.model, result.response_id) == ("served-model", "chatcmpl-test")
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.total_tokens) == (20, 7, 27)

    assert str(requests[0].url) == BASE + "chat/completions"
    body = json.loads(requests[0].content)
    assert body["messages"] == [{"role": "system", "content": "Be careful."}, {"role": "user", "content": "Question?"}]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["max_tokens"] == 500
    assert requests[0].headers["authorization"] == "Bearer gemini-test-secret"


def test_structured_output_not_matching_schema_raises():
    handler = lambda req: httpx.Response(200, json=completion({"content": '{"status": 5, "extra": 1}'}))
    with pytest.raises(AIResponseError):
        structured(make_client(handler), schema=Plan)


def test_structured_refusal_raises():
    handler = lambda req: httpx.Response(200, json=completion({"content": None, "refusal": "No."}))
    with pytest.raises(AIRefusalError):
        structured(make_client(handler))


def test_truncated_structured_output_raises():
    handler = lambda req: httpx.Response(200, json=completion({"content": '{"stat'}, finish="length"))
    with pytest.raises(AIResponseError):
        structured(make_client(handler))


# --- tool calling ---------------------------------------------------------------------

def tool_call(call_id: str, name: str, args: dict, extra: dict | None = None) -> dict:
    call = {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
    if extra:
        call["extra_content"] = extra
    return call


def test_tool_turn_returns_calls_and_keeps_thought_signature():
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(200, json=completion(
            {"content": None, "tool_calls": [tool_call("c1", "search_sources", {"query": "Meerut 1857"}, SIGNATURE),
                                             tool_call("c2", "search_sources", {"query": "sepoy"})]},
            finish="tool_calls"))

    turn = make_client(handler).generate_with_tools(
        model="gemini-x", instructions="You are a scout.", input_items=[user_item("Find works.")], tools=[SEARCH])
    assert [(c.call_id, c.name, json.loads(c.arguments)) for c in turn.tool_calls] == [
        ("c1", "search_sources", {"query": "Meerut 1857"}), ("c2", "search_sources", {"query": "sepoy"})]
    assert turn.text is None
    assert turn.items[0] == {"type": "function_call", "call_id": "c1", "name": "search_sources",
                             "arguments": '{"query": "Meerut 1857"}', "extra_content": SIGNATURE}
    assert "extra_content" not in turn.items[1]

    body = json.loads(requests[0].content)
    assert body["tools"] == [{"type": "function", "function": {
        "name": "search_sources", "description": "Search the catalogue.", "parameters": SEARCH.parameters,
        "strict": True}}]


def test_second_turn_sends_history_back_in_chat_format():
    """The agent runtime's history (user, function_call items, tool results) round-trips."""
    replies = iter([
        completion({"content": None, "tool_calls": [tool_call("c1", "search_sources", {"query": "q"}, SIGNATURE)]},
                   finish="tool_calls"),
        completion({"content": None, "tool_calls": [tool_call("c2", "finish", {"summary": "done"})]},
                   finish="tool_calls"),
    ])
    requests = []

    def handler(req):
        requests.append(json.loads(req.content))
        return httpx.Response(200, json=next(replies))

    client = make_client(handler)
    items = [user_item("Find works.")]
    first = client.generate_with_tools(model="gemini-x", instructions="i", input_items=items, tools=[SEARCH])
    items.extend(first.items)
    items.append(tool_result_item("c1", '{"results": []}'))
    second = client.generate_with_tools(model="gemini-x", instructions="i", input_items=items, tools=[SEARCH])
    assert second.tool_calls[0].name == "finish"

    assert requests[1]["messages"] == [
        {"role": "system", "content": "i"},
        {"role": "user", "content": "Find works."},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "search_sources", "arguments": '{"query": "q"}'},
             "extra_content": SIGNATURE}]},
        {"role": "tool", "tool_call_id": "c1", "content": '{"results": []}'},
    ]


def test_text_only_turn():
    handler = lambda req: httpx.Response(200, json=completion({"content": "I am done."}))
    turn = make_client(handler).generate_with_tools(
        model="gemini-x", instructions="i", input_items=[user_item("x")], tools=[SEARCH])
    assert turn.tool_calls == () and turn.items == () and turn.text == "I am done."


def test_truncated_tool_turn_raises():
    handler = lambda req: httpx.Response(200, json=completion({"content": ""}, finish="length"))
    with pytest.raises(AIResponseError):
        make_client(handler).generate_with_tools(
            model="gemini-x", instructions="i", input_items=[user_item("x")], tools=[SEARCH])


def test_content_filter_is_a_refusal():
    handler = lambda req: httpx.Response(200, json=completion({"content": ""}, finish="content_filter"))
    with pytest.raises(AIRefusalError):
        make_client(handler).generate_with_tools(
            model="gemini-x", instructions="i", input_items=[user_item("x")], tools=[SEARCH])


# --- history translation ----------------------------------------------------------------

def test_to_messages_groups_parallel_calls_and_drops_responses_only_items():
    items = [
        user_item("goal"),
        {"type": "reasoning", "id": "rs_1", "summary": []},  # from a Responses provider
        {"type": "function_call", "call_id": "a", "name": "s", "arguments": "{}"},
        {"type": "function_call", "call_id": "b", "name": "s", "arguments": ""},
        tool_result_item("a", "ra"),
        tool_result_item("b", "rb"),
        user_item("wrap up"),
        {"type": "function_call", "call_id": "c", "name": "finish", "arguments": "{}"},
    ]
    messages = to_messages("sys", items)
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool", "tool", "user", "assistant"]
    assert [c["id"] for c in messages[2]["tool_calls"]] == ["a", "b"]
    assert messages[2]["tool_calls"][1]["function"]["arguments"] == "{}"
    assert [c["id"] for c in messages[6]["tool_calls"]] == ["c"]


def test_tool_calls_from_another_provider_get_googles_placeholder_signature():
    """A run that fell back to Groq and returns: Gemini rejects unsigned tool calls (HTTP 400)."""
    requests = []

    def handler(req):
        requests.append(json.loads(req.content))
        return httpx.Response(200, json=completion({"content": "done"}))

    groq_call = {"type": "function_call", "call_id": "fc_1", "name": "search_sources", "arguments": "{}",
                 "id": "fc_1", "status": "completed"}
    gemini_call = {"type": "function_call", "call_id": "c2", "name": "search_sources", "arguments": "{}",
                   "extra_content": SIGNATURE}
    history = [user_item("goal"), groq_call, tool_result_item("fc_1", "r1"), gemini_call, tool_result_item("c2", "r2")]
    make_client(handler).generate_with_tools(model="gemini-x", instructions="i", input_items=history, tools=[SEARCH])
    calls = [m["tool_calls"][0] for m in requests[0]["messages"] if m.get("tool_calls")]
    assert calls[0]["extra_content"] == {"google": {"thought_signature": "skip_thought_signature_validator"}}
    assert calls[1]["extra_content"] == SIGNATURE  # Gemini's own signature is kept


def test_placeholder_only_for_google():
    client = ChatCompletionsClient("k", provider="othercloud", base_url=BASE)
    assert client._unsigned_call is None


# --- usage -------------------------------------------------------------------------------

def test_thinking_tokens_count_as_output():
    """Gemini reports thinking tokens only in the total; they are billed as output."""

    class U:
        prompt_tokens, completion_tokens, total_tokens = 5, 14, 203

    usage = usage_of(U())
    assert (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (5, 198, 203)
    assert usage_of(None).total_tokens is None


# --- streaming ---------------------------------------------------------------------------

def sse(chunks: list[dict]) -> bytes:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def chunk(delta: dict | None = None, finish: str | None = None, usage: dict | None = None) -> dict:
    return {"id": "chatcmpl-s", "object": "chat.completion.chunk", "created": 1700000000, "model": "served-model",
            "choices": [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": finish}],
            **({"usage": usage} if usage else {})}


def stream_response(chunks):
    return lambda req: httpx.Response(200, content=sse(chunks), headers={"content-type": "text/event-stream"})


def test_stream_yields_text_then_usage():
    requests = []
    chunks = [chunk({"role": "assistant", "content": "Hello"}), chunk({"content": " world"}, finish="stop"),
              chunk(usage={"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6})]

    def handler(req):
        requests.append(json.loads(req.content))
        return stream_response(chunks)(req)

    out = list(make_client(handler).stream_text(model="gemini-x", instructions="i", input_items=[user_item("hi")]))
    assert out[:2] == ["Hello", " world"]
    end = out[-1]
    assert isinstance(end, StreamEnd)
    assert (end.model, end.response_id, end.usage.total_tokens) == ("served-model", "chatcmpl-s", 6)
    assert requests[0]["stream"] is True and requests[0]["stream_options"] == {"include_usage": True}


def test_stream_cut_off_raises():
    with pytest.raises(AIResponseError):
        list(make_client(stream_response([chunk({"content": "Hel"})])).stream_text(
            model="gemini-x", instructions="i", input_items=[user_item("hi")]))


def test_stream_truncated_raises():
    with pytest.raises(AIResponseError):
        list(make_client(stream_response([chunk({"content": "Hel"}, finish="length")])).stream_text(
            model="gemini-x", instructions="i", input_items=[user_item("hi")]))


# --- errors and configuration -----------------------------------------------------------

def test_overloaded_model_is_retried_then_succeeds():
    """Google answers 503 'high demand' when a model is busy; the SDK retries it."""
    calls = []

    def handler(req):
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(503, json={"error": {"message": "high demand"}}, headers=FAST_RETRY)
        return httpx.Response(200, json=completion({"content": '{"status": "ok"}'}))

    assert structured(make_client(handler)).output.status == "ok"
    assert len(calls) == 2


def test_overload_after_retries_is_a_service_error():
    handler = lambda req: httpx.Response(503, json={"error": {"message": "high demand"}}, headers=FAST_RETRY)
    with pytest.raises(AIServiceError):
        structured(make_client(handler, max_retries=1))


def test_rate_limit_maps_to_rate_limit_error():
    handler = lambda req: httpx.Response(429, json={"error": {"message": "quota"}}, headers=FAST_RETRY)
    with pytest.raises(AIRateLimitError):
        structured(make_client(handler, max_retries=0))


def test_retired_model_maps_to_authentication_error_without_the_key():
    handler = lambda req: httpx.Response(404, json={"error": {"message": "model not found"}})
    with pytest.raises(AIAuthenticationError) as info:
        structured(make_client(handler))
    assert "gemini-test-secret" not in str(info.value)


def test_missing_key_or_model_is_configuration_error():
    with pytest.raises(AIConfigurationError):
        ChatCompletionsClient("")
    client = make_client(lambda req: httpx.Response(500))
    with pytest.raises(AIConfigurationError):
        client.generate_structured(model="", instructions="i", input_text="x", schema=HealthCheckOutput)
    with pytest.raises(AIConfigurationError):
        client.generate_with_tools(model="", instructions="i", input_items=[], tools=[])
    with pytest.raises(AIConfigurationError):
        list(client.stream_text(model="", instructions="i", input_items=[]))
