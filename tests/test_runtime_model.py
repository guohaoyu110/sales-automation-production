"""Model client and retry policy (task 4.3).

Validates: Requirements 6.1, 2.5

HTTP behaviour is checked with httpx.MockTransport and a dummy key. No network call is made.
"""

import json

import httpx
import pytest

from src.runtime.model import (
    DeepSeekChatModel,
    ModelClientError,
    ModelResponseError,
    ModelServerError,
    ModelTimeoutError,
    ModelTransportError,
    complete_with_retry,
)
from src.runtime.policy import AgentPolicy, RunDeadlineExceeded
from runtime_support import FakeClock, ScriptedModel, reply
from src.utils.config_manager import LLMConfig

DUMMY_KEY = "test-key-not-real-0000"


def _llm_config() -> LLMConfig:
    return LLMConfig(
        provider="deepseek", api_key=DUMMY_KEY, base_url="https://example.invalid/v1",
        model="deepseek-chat", temperature=0.1, max_tokens=500,
    )


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ---- retry policy --------------------------------------------------------------

def test_timeout_then_success_retries_with_exponential_backoff():
    clock = FakeClock()
    model = ScriptedModel([ModelTimeoutError("t1"), ModelTimeoutError("t2"), reply("ok")])
    attempts = []

    result = complete_with_retry(
        model, [], [], AgentPolicy(), deadline=clock() + 45, clock=clock, sleep=clock.sleep,
        on_attempt=lambda n, outcome: attempts.append((n, type(outcome).__name__)),
    )

    assert result.content == "ok"
    assert clock.sleeps == [1.0, 2.0]
    assert attempts == [(0, "ModelTimeoutError"), (1, "ModelTimeoutError"), (2, "ModelReply")]


def test_server_error_is_retried_and_gives_up_after_two_retries():
    clock = FakeClock()
    model = ScriptedModel([ModelServerError("503"), ModelServerError("503"), ModelServerError("503")])

    with pytest.raises(ModelServerError):
        complete_with_retry(model, [], [], AgentPolicy(), deadline=clock() + 45, clock=clock, sleep=clock.sleep)

    assert len(model.calls) == 3
    assert clock.sleeps == [1.0, 2.0]


@pytest.mark.parametrize("error", [ModelClientError("400"), ModelResponseError("bad shape"), ModelTransportError("x")])
def test_non_retryable_errors_fail_on_the_first_attempt(error):
    clock = FakeClock()
    model = ScriptedModel([error])

    with pytest.raises(type(error)):
        complete_with_retry(model, [], [], AgentPolicy(), deadline=clock() + 45, clock=clock, sleep=clock.sleep)

    assert len(model.calls) == 1
    assert clock.sleeps == []


def test_each_attempt_is_capped_by_the_model_timeout_and_the_time_left():
    clock = FakeClock()
    model = ScriptedModel([reply("ok")])

    complete_with_retry(model, [], [], AgentPolicy(), deadline=clock() + 12, clock=clock, sleep=clock.sleep)

    assert model.calls[0]["timeout_s"] == pytest.approx(12.0)  # time left (12 s) is below 30 s


def test_retry_is_skipped_when_the_backoff_would_pass_the_run_deadline():
    clock = FakeClock()
    model = ScriptedModel([ModelTimeoutError("t1"), ModelTimeoutError("t2"), reply("never")])

    # Deadline 2.5 s away. The first retry waits 1 s (fits). The second would wait 2 s more (does not fit).
    with pytest.raises(ModelTimeoutError):
        complete_with_retry(
            model, [], [], AgentPolicy(), deadline=clock() + 2.5, clock=clock, sleep=clock.sleep,
        )

    assert len(model.calls) == 2
    assert clock.sleeps == [1.0]


def test_no_model_call_when_the_run_deadline_has_passed():
    clock = FakeClock()
    model = ScriptedModel([reply("never")])

    with pytest.raises(RunDeadlineExceeded):
        complete_with_retry(model, [], [], AgentPolicy(), deadline=clock() - 1, clock=clock, sleep=clock.sleep)

    assert model.calls == []


# ---- DeepSeek HTTP client -------------------------------------------------------

def test_successful_call_parses_tool_calls_usage_and_sends_tools():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "model": "deepseek-flash",
            "choices": [{"message": {
                "role": "assistant", "content": None,
                "tool_calls": [{"id": "call_1", "type": "function",
                                "function": {"name": "fitment_lookup", "arguments": "{\"make\": \"toyota\"}"}}],
            }}],
            "usage": {"prompt_tokens": 462, "completion_tokens": 111, "total_tokens": 573},
        })

    model = DeepSeekChatModel(_llm_config(), client=_client(handler))
    tools = [{"type": "function", "function": {"name": "fitment_lookup", "parameters": {}}}]
    result = model.complete([{"role": "user", "content": "hi"}], tools, timeout_s=5.0)

    assert seen["auth"] == f"Bearer {DUMMY_KEY}"
    assert seen["body"]["tools"] == tools and seen["body"]["tool_choice"] == "auto"
    assert result.tool_calls[0].name == "fitment_lookup"
    assert result.tool_calls[0].arguments == "{\"make\": \"toyota\"}"
    assert (result.prompt_tokens, result.completion_tokens) == (462, 111)
    assert result.response_model == "deepseek-flash"


def test_request_without_tools_omits_tool_fields():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": {}})

    DeepSeekChatModel(_llm_config(), client=_client(handler)).complete([], [], timeout_s=5.0)

    assert "tools" not in seen["body"]


def _read_timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow")


def _connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused")


@pytest.mark.parametrize(
    "handler, expected",
    [
        (_read_timeout, ModelTimeoutError),
        (lambda request: httpx.Response(503, text="unavailable"), ModelServerError),
        (lambda request: httpx.Response(400, text="bad request"), ModelClientError),
        (_connect_error, ModelTransportError),
        (lambda request: httpx.Response(200, text="not json"), ModelResponseError),
        (lambda request: httpx.Response(200, json={"choices": []}), ModelResponseError),
    ],
)
def test_http_outcomes_map_to_model_errors(handler, expected):
    model = DeepSeekChatModel(_llm_config(), client=_client(handler))

    with pytest.raises(expected) as info:
        model.complete([], [], timeout_s=5.0)

    assert DUMMY_KEY not in str(info.value)


def test_client_error_carries_the_endpoint_message_with_the_key_removed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": f"tools[0] is invalid, echo {DUMMY_KEY}"}})

    model = DeepSeekChatModel(_llm_config(), client=_client(handler))

    with pytest.raises(ModelClientError) as info:
        model.complete([], [], timeout_s=5.0)

    assert "tools[0] is invalid" in str(info.value)
    assert DUMMY_KEY not in str(info.value)
    assert "<redacted>" in str(info.value)
