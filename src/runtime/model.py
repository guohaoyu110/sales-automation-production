"""Chat model client with tool calling, and the retry policy for model calls (Requirement 6.1).

DeepSeek is reached through its OpenAI-compatible API (LLMConfig from .env). The API key is
sent only in the Authorization header. It is not stored on exceptions, logged, or returned.

Retries apply only to timeouts and 5xx responses. Malformed responses and 4xx responses
are not retried. Output that fails schema validation is handled by the caller, which
does not retry it either.
"""

import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol, Sequence

import httpx

from src.runtime.policy import AgentPolicy, RunDeadlineExceeded
from src.utils.config_manager import LLMConfig, get_config
from src.utils.key_config import has_api_key


class ModelError(Exception):
    error_type = "ModelError"
    retryable = False
    # Time spent on the failed call, set by DeepSeekChatModel.complete for the trace. None if unknown.
    latency_ms: float | None = None


def _timed(error: ModelError, started: float) -> ModelError:
    error.latency_ms = (time.monotonic() - started) * 1000
    return error


class ModelTimeoutError(ModelError):
    error_type = "ModelTimeout"
    retryable = True


class ModelServerError(ModelError):
    error_type = "ModelServerError"
    retryable = True


class ModelClientError(ModelError):
    error_type = "ModelClientError"


class ModelTransportError(ModelError):
    error_type = "ModelTransportError"


class ModelResponseError(ModelError):
    error_type = "ModelResponseError"


class ModelNotConfiguredError(ModelError):
    """No API key is configured. Raised before any request, and not retried (task 10.2)."""
    error_type = "ModelNotConfigured"


@dataclass(frozen=True)
class ToolCallRequest:
    id: str
    name: str
    arguments: str  # raw JSON text, as the model wrote it


@dataclass(frozen=True)
class ModelReply:
    content: str | None
    tool_calls: tuple[ToolCallRequest, ...]
    response_model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float


class ChatModel(Protocol):
    def complete(self, messages: Sequence[dict[str, Any]], tools: Sequence[dict[str, Any]], timeout_s: float) -> ModelReply:
        ...


class DeepSeekChatModel:
    """Calls POST {base_url}/chat/completions with the tools parameter."""

    def __init__(self, config: LLMConfig, client: httpx.Client | None = None) -> None:
        self._config = config
        self._url = config.base_url.rstrip("/") + "/chat/completions"
        self._client = client or httpx.Client()

    @classmethod
    def from_config(cls) -> "DeepSeekChatModel":
        return cls(get_config().llm)

    @property
    def model_name(self) -> str:
        return self._config.model

    def complete(self, messages: Sequence[dict[str, Any]], tools: Sequence[dict[str, Any]], timeout_s: float) -> ModelReply:
        if not has_api_key(self._config.api_key):
            # Nothing is sent without a key. The agent degrades on this error (Requirement 6.2).
            raise ModelNotConfiguredError("未配置 OPENAI_API_KEY，未调用模型")
        payload: dict[str, Any] = {
            "model": self._config.model,
            "messages": list(messages),
            "temperature": self._config.temperature,
            "max_tokens": self._config.max_tokens,
        }
        if tools:
            payload["tools"] = list(tools)
            payload["tool_choice"] = "auto"
        headers = {
            "Authorization": f"Bearer {self._config.api_key}",
            "Content-Type": "application/json",
        }

        started = time.monotonic()
        try:
            response = self._client.post(self._url, json=payload, headers=headers, timeout=timeout_s)
        except httpx.TimeoutException:
            raise _timed(ModelTimeoutError(f"no response within {timeout_s:.1f}s"), started) from None
        except httpx.HTTPError as exc:
            raise _timed(ModelTransportError(f"request failed: {type(exc).__name__}"), started) from None
        latency_ms = (time.monotonic() - started) * 1000

        if response.status_code >= 500:
            raise _timed(ModelServerError(f"HTTP {response.status_code}: {self._excerpt(response)}"), started)
        if response.status_code >= 400:
            raise _timed(ModelClientError(f"HTTP {response.status_code}: {self._excerpt(response)}"), started)
        try:
            return _parse_reply(response, default_model=self._config.model, latency_ms=latency_ms)
        except ModelError as exc:
            raise _timed(exc, started) from None

    def _excerpt(self, response: httpx.Response) -> str:
        """The endpoint's error message, shortened and with the API key removed."""
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = response.text
        text = " ".join(str(message).split())[:200]
        if self._config.api_key:
            text = text.replace(self._config.api_key, "<redacted>")
        return text


def _parse_reply(response: httpx.Response, default_model: str, latency_ms: float) -> ModelReply:
    try:
        data = response.json()
        choice = data["choices"][0]
        message = choice["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ModelResponseError("response does not have the expected chat completion shape") from None

    tool_calls: list[ToolCallRequest] = []
    for raw_call in message.get("tool_calls") or []:
        try:
            function = raw_call["function"]
            tool_calls.append(
                ToolCallRequest(
                    id=str(raw_call["id"]),
                    name=str(function["name"]),
                    arguments=str(function.get("arguments") or "{}"),
                )
            )
        except (KeyError, TypeError):
            raise ModelResponseError("tool call is missing id or function") from None

    usage = data.get("usage") or {}
    content = message.get("content")
    return ModelReply(
        content=content if isinstance(content, str) else None,
        tool_calls=tuple(tool_calls),
        response_model=str(data.get("model") or default_model),
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
        latency_ms=latency_ms,
    )


def complete_with_retry(
    model: ChatModel,
    messages: Sequence[dict[str, Any]],
    tools: Sequence[dict[str, Any]],
    policy: AgentPolicy,
    *,
    deadline: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    on_attempt: Callable[[int, ModelReply | ModelError], None] | None = None,
) -> ModelReply:
    """Call the model, retrying timeouts and 5xx with exponential backoff.

    Each attempt is capped at min(model_timeout_s, time left in the run). A retry is
    skipped when its backoff would pass the run deadline. Raises the last ModelError,
    or RunDeadlineExceeded when the run deadline has already passed.
    """
    attempt = 0
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            raise RunDeadlineExceeded("run deadline reached before a model call")
        try:
            reply = model.complete(messages, tools, min(policy.model_timeout_s, remaining))
        except ModelError as exc:
            if on_attempt is not None:
                on_attempt(attempt, exc)
            if not exc.retryable or attempt >= policy.model_max_retries:
                raise
            delay = policy.backoff_base_s * (2 ** attempt)
            if clock() + delay >= deadline:
                raise
            sleep(delay)
            attempt += 1
            continue
        if on_attempt is not None:
            on_attempt(attempt, reply)
        return reply
