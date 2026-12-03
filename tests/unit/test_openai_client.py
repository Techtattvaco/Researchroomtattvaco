"""OpenAIClient against the real OpenAI SDK with a mocked HTTP transport.

No network calls are made. These tests verify request construction, structured
output parsing, refusal/truncation handling, retry behaviour and error mapping.
They do NOT prove compatibility with the live API; see the Settings page
connection test for that.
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
from integrations.openai_client import OpenAIClient
from prompts.health_check import HealthCheckOutput


class Plan(BaseModel):
    questions: list[str]


def response_json(content: list[dict], status: str = "completed", **extra) -> dict:
    body = {
        "id": "resp_test", "object": "response", "created_at": 1700000000, "status": status,
        "model": "served-model",
        "output": [{"type": "message", "id": "msg_1", "status": "completed", "role": "assistant",
                    "content": content}],
        "usage": {"input_tokens": 20, "input_tokens_details": {"cached_tokens": 0},
                  "output_tokens": 7, "output_tokens_details": {"reasoning_tokens": 0},
                  "total_tokens": 27},
        "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
    }
    body.update(extra)
    return body


def text(payload: str) -> list[dict]:
    return [{"type": "output_text", "text": payload, "annotations": []}]


# Retry-After of 0 ms keeps retry tests fast while exercising the SDK's retry loop.
FAST_RETRY = {"retry-after-ms": "0"}


def make_client(handler, max_retries: int = 2) -> OpenAIClient:
    transport = httpx.MockTransport(handler)
    return OpenAIClient("sk-test-secret", max_retries=max_retries,
                        http_client=httpx.Client(transport=transport))


def call(client, schema=HealthCheckOutput, **kw):
    return client.generate_structured(
        model="configured-model", instructions="Be careful.", input_text="Question?", schema=schema, **kw
    )


def test_success_parses_structured_output_and_usage():
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(200, json=response_json(text('{"status": "ok"}')))

    result = call(make_client(handler))
    assert result.output == HealthCheckOutput(status="ok")
    assert result.model == "served-model"
    assert result.response_id == "resp_test"
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.total_tokens) == (20, 7, 27)
    assert result.latency_ms >= 0

    body = json.loads(requests[0].content)
    assert body["model"] == "configured-model"
    assert body["instructions"] == "Be careful."
    assert body["input"] == "Question?"
    assert body["store"] is False
    assert body["text"]["format"]["type"] == "json_schema"
    assert body["text"]["format"]["strict"] is True
    assert "max_output_tokens" not in body
    assert requests[0].headers["authorization"] == "Bearer sk-test-secret"


def test_max_output_tokens_forwarded():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=response_json(text('{"status": "ok"}')))

    call(make_client(handler), max_output_tokens=300)
    assert bodies[0]["max_output_tokens"] == 300


def test_nested_schema():
    handler = lambda req: httpx.Response(200, json=response_json(text('{"questions": ["a", "b"]}')))
    assert call(make_client(handler), schema=Plan).output.questions == ["a", "b"]


def test_refusal_raises_refusal_error():
    handler = lambda req: httpx.Response(
        200, json=response_json([{"type": "refusal", "refusal": "I can't help with that."}])
    )
    with pytest.raises(AIRefusalError):
        call(make_client(handler))


def test_incomplete_response_raises():
    handler = lambda req: httpx.Response(
        200, json=response_json(text('{"status": "ok"}'), status="incomplete",
                                incomplete_details={"reason": "max_output_tokens"})
    )
    with pytest.raises(AIResponseError):
        call(make_client(handler))


def test_output_not_matching_schema_raises():
    handler = lambda req: httpx.Response(200, json=response_json(text('{"status": "maybe"}')))
    with pytest.raises(AIResponseError):
        call(make_client(handler))


def test_server_error_is_retried_then_succeeds():
    attempts = []

    def handler(req):
        attempts.append(req)
        if len(attempts) < 3:
            return httpx.Response(500, json={"error": {"message": "boom"}}, headers=FAST_RETRY)
        return httpx.Response(200, json=response_json(text('{"status": "ok"}')))

    assert call(make_client(handler, max_retries=2)).output.status == "ok"
    assert len(attempts) == 3


def test_rate_limit_exhausts_retries():
    attempts = []

    def handler(req):
        attempts.append(req)
        return httpx.Response(429, json={"error": {"message": "slow down"}}, headers=FAST_RETRY)

    with pytest.raises(AIRateLimitError):
        call(make_client(handler, max_retries=2))
    assert len(attempts) == 3


def test_authentication_error_is_not_retried():
    attempts = []

    def handler(req):
        attempts.append(req)
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with pytest.raises(AIAuthenticationError):
        call(make_client(handler))
    assert len(attempts) == 1


def test_unknown_model_maps_to_authentication_error():
    handler = lambda req: httpx.Response(404, json={"error": {"message": "model not found"}})
    with pytest.raises(AIAuthenticationError):
        call(make_client(handler))


def test_provider_json_generation_failure_is_retried_once():
    attempts = []
    failure = {"error": {"message": "Failed to generate JSON. Please adjust your prompt.",
                         "type": "invalid_request_error", "code": "json_validate_failed"}}

    def handler(req):
        attempts.append(req)
        if len(attempts) == 1:
            return httpx.Response(400, json=failure)
        return httpx.Response(200, json=response_json(text('{"status": "ok"}')))

    assert call(make_client(handler)).output.status == "ok"
    assert len(attempts) == 2


def test_persistent_json_generation_failure_raises_after_one_retry():
    attempts = []
    failure = {"error": {"message": "Failed to generate JSON.", "code": "json_validate_failed"}}

    def handler(req):
        attempts.append(req)
        return httpx.Response(400, json=failure)

    with pytest.raises(AIResponseError):
        call(make_client(handler))
    assert len(attempts) == 2


def test_bad_request_maps_to_response_error():
    attempts = []

    def handler(req):
        attempts.append(req)
        return httpx.Response(400, json={"error": {"message": "invalid schema"}})

    with pytest.raises(AIResponseError):
        call(make_client(handler))
    assert len(attempts) == 1, "ordinary 400s are not retried"


def test_connection_failure_maps_to_service_error():
    def handler(req):
        raise httpx.ConnectError("unreachable", request=req)

    with pytest.raises(AIServiceError):
        call(make_client(handler, max_retries=0))


def test_missing_key_or_model_is_configuration_error():
    with pytest.raises(AIConfigurationError):
        OpenAIClient("")
    client = make_client(lambda req: httpx.Response(200, json=response_json(text('{"status":"ok"}'))))
    with pytest.raises(AIConfigurationError):
        client.generate_structured(model="", instructions="i", input_text="x", schema=HealthCheckOutput)


def test_compatible_provider_uses_base_url():
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(200, json=response_json(text('{"status": "ok"}')))

    client = OpenAIClient(
        "gsk-test", provider="groq", base_url="https://api.groq.com/openai/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert client.provider == "groq"
    call(client)
    assert str(requests[0].url) == "https://api.groq.com/openai/v1/responses"


def test_error_messages_never_contain_the_key():
    handler = lambda req: httpx.Response(401, json={"error": {"message": "bad key"}})
    with pytest.raises(AIAuthenticationError) as info:
        call(make_client(handler))
    assert "sk-test-secret" not in str(info.value)


def test_tool_turn_drops_gemini_fields_from_history():
    """A run that moved here from Google carries Gemini's thought signature; it is not sent."""
    from integrations.llm import ToolSpec, tool_result_item, user_item

    requests = []

    def handler(req):
        requests.append(json.loads(req.content))
        return httpx.Response(200, json=response_json([], output=[
            {"type": "function_call", "id": "fc_9", "call_id": "call_9", "name": "finish",
             "arguments": '{"summary": "done"}', "status": "completed"}]))

    signed = {"type": "function_call", "call_id": "c1", "name": "search", "arguments": "{}",
              "extra_content": {"google": {"thought_signature": "sig"}}}
    history = [user_item("goal"), signed, tool_result_item("c1", "r")]
    turn = make_client(handler).generate_with_tools(
        model="m", instructions="i", input_items=history,
        tools=[ToolSpec("finish", "Report.", {"type": "object", "properties": {}, "required": [],
                                              "additionalProperties": False})])
    assert [(c.name, c.call_id) for c in turn.tool_calls] == [("finish", "call_9")]
    sent = requests[0]["input"][1]
    assert "extra_content" not in sent and sent["call_id"] == "c1"
    assert "extra_content" in history[1]  # the caller's history is not modified
