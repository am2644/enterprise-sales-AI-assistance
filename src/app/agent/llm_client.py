"""Resilient OpenAI-compatible chat-completions client.

The ``LLMClient`` protocol keeps the orchestrator decoupled from the network so
tests can inject deterministic mock models.  ``OpenAICompatibleLLMClient``
speaks ``POST {base_url}/chat/completions`` with OpenAI tool-calling payloads
and maps transport failures onto a small typed error taxonomy:

- ``LLMTimeoutError``       request timed out (no retry)
- ``LLMRateLimitError``     HTTP 429 / transient 5xx after bounded retries
- ``LLMServiceError``       transport errors and non-retryable 4xx failures
- ``LLMInvalidOutputError`` provider returned malformed or empty output
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import httpx

from app.core.config import Settings, get_settings

DEFAULT_BACKOFF_BASE_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 8.0


class LLMError(Exception):
    """Base class for all LLM client failures."""


class LLMTimeoutError(LLMError):
    pass


class LLMRateLimitError(LLMError):
    pass


class LLMServiceError(LLMError):
    pass


class LLMInvalidOutputError(LLMError):
    pass


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class LLMToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class LLMResponse:
    content: str | None
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str | None = None
    finish_reason: str | None = None


@runtime_checkable
class LLMClient(Protocol):
    def chat_completion(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        """Return one assistant turn (text and/or tool calls)."""
        ...


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


class OpenAICompatibleLLMClient:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float = 30.0,
        max_retries: int = 2,
        temperature: float = 0.0,
        backoff_base: float = DEFAULT_BACKOFF_BASE_SECONDS,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._timeout = timeout
        self._max_retries = max_retries
        self._temperature = temperature
        self._backoff_base = backoff_base
        self._transport = transport
        self._sleep = sleep

    def _retry_delay(self, attempt: int, retry_after: str | None) -> float:
        delay = min(self._backoff_base * (2**attempt), MAX_BACKOFF_SECONDS)
        if retry_after is not None:
            try:
                requested = float(retry_after)
            except ValueError:
                requested = None
            if requested is not None and requested >= 0:
                delay = min(requested, MAX_BACKOFF_SECONDS * 2)
        return delay

    def _build_payload(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [dict(message) for message in messages],
            "temperature": self._temperature,
        }
        if tools:
            payload["tools"] = list(tools)
            payload["tool_choice"] = "auto"
        return payload

    def _parse_response(self, data: Any) -> LLMResponse:
        if not isinstance(data, dict):
            raise LLMInvalidOutputError("LLM response payload was not a JSON object")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMInvalidOutputError("LLM response contained no choices")
        choice = choices[0]
        if not isinstance(choice, dict):
            raise LLMInvalidOutputError("LLM response choice was malformed")
        message = choice.get("message")
        if not isinstance(message, dict):
            raise LLMInvalidOutputError("LLM response message was malformed")

        raw_content = message.get("content")
        content = raw_content if isinstance(raw_content, str) else None

        raw_tool_calls = message.get("tool_calls") or []
        if not isinstance(raw_tool_calls, list):
            raise LLMInvalidOutputError("LLM response tool_calls was malformed")
        tool_calls: list[LLMToolCall] = []
        for index, raw_call in enumerate(raw_tool_calls):
            if not isinstance(raw_call, dict):
                raise LLMInvalidOutputError("LLM tool call entry was malformed")
            function = raw_call.get("function")
            if not isinstance(function, dict):
                raise LLMInvalidOutputError("LLM tool call is missing a function object")
            name = function.get("name")
            if not isinstance(name, str) or not name.strip():
                raise LLMInvalidOutputError("LLM tool call is missing a function name")
            raw_arguments = function.get("arguments", "")
            if isinstance(raw_arguments, (dict, list)):
                arguments = json.dumps(raw_arguments, ensure_ascii=False)
            elif isinstance(raw_arguments, str):
                arguments = raw_arguments
            elif raw_arguments is None:
                arguments = ""
            else:
                arguments = str(raw_arguments)
            call_id = raw_call.get("id") or f"call_{index}"
            tool_calls.append(
                LLMToolCall(id=str(call_id), name=name.strip(), arguments=arguments)
            )

        if not tool_calls and (content is None or not content.strip()):
            raise LLMInvalidOutputError("LLM returned an empty response")

        raw_usage = data.get("usage")
        usage_data = raw_usage if isinstance(raw_usage, dict) else {}
        usage = TokenUsage(
            prompt_tokens=_optional_int(usage_data.get("prompt_tokens")),
            completion_tokens=_optional_int(usage_data.get("completion_tokens")),
            total_tokens=_optional_int(usage_data.get("total_tokens")),
        )
        model = data.get("model")
        finish_reason = choice.get("finish_reason")
        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            usage=usage,
            model=model if isinstance(model, str) and model else self._model,
            finish_reason=finish_reason if isinstance(finish_reason, str) else None,
        )

    def chat_completion(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        url = f"{self._base_url.rstrip('/')}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload = self._build_payload(messages, tools)

        attempts = self._max_retries + 1
        last_error = "unknown error"
        last_status: int | None = None
        for attempt in range(attempts):
            try:
                with httpx.Client(
                    timeout=self._timeout, transport=self._transport
                ) as client:
                    response = client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                raise LLMTimeoutError(
                    f"LLM request timed out after {self._timeout}s "
                    f"({type(exc).__name__})"
                ) from exc
            except httpx.HTTPError as exc:
                last_error = f"transport error ({type(exc).__name__}: {exc})"
                last_status = None
                if attempt + 1 >= attempts:
                    break
                self._sleep(self._retry_delay(attempt, None))
                continue

            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                last_status = response.status_code
                if attempt + 1 >= attempts:
                    break
                self._sleep(
                    self._retry_delay(attempt, response.headers.get("Retry-After"))
                )
                continue
            if response.status_code >= 400:
                raise LLMServiceError(
                    f"LLM request failed with HTTP {response.status_code}: "
                    f"{response.text[:300]}"
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise LLMInvalidOutputError(
                    "LLM response was not valid JSON"
                ) from exc
            return self._parse_response(data)

        if last_status is not None and (last_status == 429 or last_status >= 500):
            raise LLMRateLimitError(
                "LLM request was rate limited or transiently unavailable after "
                f"{attempts} attempt(s): {last_error}"
            )
        raise LLMServiceError(
            f"LLM request failed after {attempts} attempt(s): {last_error}"
        )


def build_llm_client(settings: Settings | None = None) -> OpenAICompatibleLLMClient:
    cfg = settings or get_settings()
    return OpenAICompatibleLLMClient(
        api_key=cfg.resolved_llm_api_key,
        base_url=cfg.resolved_llm_base_url,
        model=cfg.llm_model,
        timeout=cfg.llm_timeout_seconds,
        max_retries=cfg.llm_max_retries,
        temperature=cfg.llm_temperature,
    )
