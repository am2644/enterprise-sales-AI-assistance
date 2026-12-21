import json

import httpx
import pytest

from app.agent.llm_client import (
    LLMInvalidOutputError,
    LLMRateLimitError,
    LLMServiceError,
    LLMTimeoutError,
    OpenAICompatibleLLMClient,
    TokenUsage,
)
from app.core.config import Settings


def _make_client(handler, **kwargs) -> OpenAICompatibleLLMClient:
    defaults = {
        "api_key": "test-key",
        "base_url": "https://llm.test/v1",
        "model": "test-model",
        "timeout": 5.0,
        "max_retries": 1,
        "temperature": 0.2,
        "transport": httpx.MockTransport(handler),
        "sleep": lambda _seconds: None,
    }
    defaults.update(kwargs)
    return OpenAICompatibleLLMClient(**defaults)


def _chat_response(
    *,
    content: str | None = "سلام",
    tool_calls: list | None = None,
    usage: dict | None = None,
) -> dict:
    message: dict = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "model": "provider-model",
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "stop" if not tool_calls else "tool_calls",
            }
        ],
        "usage": usage
        if usage is not None
        else {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
    }


def test_chat_completion_sends_openai_tool_payload_and_parses_usage():
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "url": str(request.url),
                "auth": request.headers.get("authorization"),
                "payload": json.loads(request.content),
            }
        )
        return httpx.Response(200, json=_chat_response())

    client = _make_client(handler)
    tools = [{"type": "function", "function": {"name": "get_net_sales"}}]
    messages = [{"role": "user", "content": "سلام"}]
    result = client.chat_completion(messages, tools)

    assert result.content == "سلام"
    assert result.tool_calls == []
    assert result.usage == TokenUsage(
        prompt_tokens=12, completion_tokens=5, total_tokens=17
    )
    assert result.model == "provider-model"
    assert result.finish_reason == "stop"

    assert len(captured) == 1
    request = captured[0]
    assert request["url"] == "https://llm.test/v1/chat/completions"
    assert request["auth"] == "Bearer test-key"
    payload = request["payload"]
    assert payload["model"] == "test-model"
    assert payload["temperature"] == 0.2
    assert payload["messages"] == messages
    assert payload["tools"] == tools
    assert payload["tool_choice"] == "auto"


def test_chat_completion_parses_tool_calls_and_dict_arguments():
    tool_calls = [
        {
            "id": "call_1",
            "type": "function",
            "function": {
                "name": "get_net_sales",
                "arguments": '{"start_date":"2026-12-01"}',
            },
        },
        {
            "id": "call_2",
            "type": "function",
            "function": {
                "name": "prepare_proforma_draft",
                "arguments": {"customer_id": 1, "service_id": 1},
            },
        },
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_chat_response(content=None, tool_calls=tool_calls, usage={}),
        )

    result = _make_client(handler).chat_completion(
        [{"role": "user", "content": "x"}]
    )
    assert result.content is None
    assert len(result.tool_calls) == 2
    assert result.tool_calls[0].name == "get_net_sales"
    assert result.tool_calls[0].arguments == '{"start_date":"2026-12-01"}'
    assert result.tool_calls[1].name == "prepare_proforma_draft"
    assert json.loads(result.tool_calls[1].arguments) == {
        "customer_id": 1,
        "service_id": 1,
    }
    assert result.usage.prompt_tokens is None


def test_timeout_raises_typed_error_without_retry():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ReadTimeout("simulated timeout", request=request)

    client = _make_client(handler, max_retries=2)
    with pytest.raises(LLMTimeoutError):
        client.chat_completion([{"role": "user", "content": "x"}])
    assert calls["count"] == 1


def test_429_retries_with_exponential_backoff_then_raises_rate_limit():
    calls = {"count": 0}
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(429, headers={"Retry-After": "0"})

    client = _make_client(handler, max_retries=2, sleep=sleeps.append)
    with pytest.raises(LLMRateLimitError):
        client.chat_completion([{"role": "user", "content": "x"}])
    assert calls["count"] == 3
    assert len(sleeps) == 2
    assert sleeps == [0.0, 0.0]


def test_429_then_success_returns_response():
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(429)
        return httpx.Response(200, json=_chat_response(content="بازیابی شد"))

    client = _make_client(handler, max_retries=1)
    result = client.chat_completion([{"role": "user", "content": "x"}])
    assert result.content == "بازیابی شد"
    assert calls["count"] == 2


def test_transient_5xx_retries_then_raises_typed_error():
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503)

    client = _make_client(handler, max_retries=1)
    with pytest.raises(LLMRateLimitError):
        client.chat_completion([{"role": "user", "content": "x"}])
    assert calls["count"] == 2


def test_non_retryable_4xx_raises_service_error_without_retry():
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(401, text="bad key")

    client = _make_client(handler, max_retries=2)
    with pytest.raises(LLMServiceError):
        client.chat_completion([{"role": "user", "content": "x"}])
    assert calls["count"] == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": ""}}]}),
        httpx.Response(200, text="not-json"),
        httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": None, "tool_calls": [{"id": "x"}]}}
                ]
            },
        ),
    ],
)
def test_malformed_or_empty_output_raises_invalid_output(response):
    def handler(_request: httpx.Request) -> httpx.Response:
        return response

    client = _make_client(handler)
    with pytest.raises(LLMInvalidOutputError):
        client.chat_completion([{"role": "user", "content": "x"}])


def test_settings_llm_defaults_and_fallbacks():
    settings = Settings(
        _env_file=None,
        llm_api_key="",
        llm_base_url="",
        llm_model="deepseek-v4-flash",
        openai_api_key="openai-key",
        openai_base_url="",
        avalai_api_key="avalai-key",
        avalai_api_url="https://api.avalai.ir/v1",
        cors_origins="http://localhost:3000, http://127.0.0.1:3000",
    )
    assert settings.resolved_llm_api_key == "openai-key"
    assert settings.resolved_llm_base_url == "https://api.avalai.ir/v1"
    assert settings.llm_timeout_seconds == 30.0
    assert settings.llm_max_retries == 2
    assert settings.llm_temperature == 0.0
    assert settings.agent_max_tool_iterations == 8
    assert settings.cors_origins_list == [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    explicit = Settings(
        _env_file=None,
        llm_api_key="llm-key",
        llm_base_url="https://llm.example/v1",
        avalai_api_key="avalai-key",
    )
    assert explicit.resolved_llm_api_key == "llm-key"
    assert explicit.resolved_llm_base_url == "https://llm.example/v1"
