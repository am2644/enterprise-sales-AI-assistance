import json

import httpx
import pytest

from app.agent.llm_client import (
    LLMInvalidOutputError,
    LLMRateLimitError,
    LLMResponse,
    LLMTimeoutError,
    LLMToolCall,
    TokenUsage,
)
from app.agent.orchestrator import (
    INVALID_OUTPUT_REPLY,
    RATE_LIMIT_REPLY,
    TIMEOUT_REPLY,
)
from app.auth.schemas import UserContext

USER = UserContext(
    user_id=1, username="sales_tehran", role="sales", branch="تهران"
)
USAGE = TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)


def _final(content: str) -> LLMResponse:
    return LLMResponse(
        content=content, tool_calls=[], usage=USAGE, model="mock-model"
    )


def _call(call_id: str, name: str, arguments) -> LLMToolCall:
    if isinstance(arguments, str):
        raw = arguments
    else:
        raw = json.dumps(arguments, ensure_ascii=False)
    return LLMToolCall(id=call_id, name=name, arguments=raw)


def _tool_response(*calls: LLMToolCall) -> LLMResponse:
    return LLMResponse(
        content=None, tool_calls=list(calls), usage=USAGE, model="mock-model"
    )


class ScriptedLLM:
    def __init__(self, steps) -> None:
        self.steps = list(steps)
        self.calls: list[dict] = []

    def chat_completion(self, messages, tools=None):
        self.calls.append(
            {"messages": [dict(message) for message in messages], "tools": tools}
        )
        if not self.steps:
            raise AssertionError("No scripted LLM responses left")
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


@pytest.mark.parametrize(
    "error",
    [
        LLMTimeoutError("upstream timeout"),
        httpx.ReadTimeout("client timeout"),
    ],
)
def test_timeout_returns_polite_persian_message_and_logs_trace(
    error, make_orchestrator
):
    llm = ScriptedLLM([error])
    orchestrator, repo, _runtime = make_orchestrator(llm)

    response = orchestrator.chat(USER, "فروش دسامبر تهران چقدر است؟")

    assert response.status == "timeout"
    assert response.reply == TIMEOUT_REPLY
    assert "متأسفم" in response.reply
    assert "هیچ عملیاتی انجام نشد" in response.reply
    assert response.tool_calls == []
    assert len(repo.traces) == 1
    trace = repo.traces[0]
    assert trace.status == "timeout"
    assert trace.error_detail
    assert trace.tool_calls == []
    assert [message.role for message in repo.messages] == ["user", "assistant"]
    assert len(llm.calls) == 1


@pytest.mark.parametrize(
    "error",
    [
        LLMRateLimitError("HTTP 429"),
        httpx.HTTPStatusError(
            "HTTP 429",
            request=httpx.Request("POST", "https://llm.test/v1/chat/completions"),
            response=httpx.Response(429),
        ),
    ],
)
def test_rate_limit_returns_clear_persian_message_and_logs_trace(
    error, make_orchestrator
):
    llm = ScriptedLLM([error])
    orchestrator, repo, _runtime = make_orchestrator(llm)

    response = orchestrator.chat(USER, "فروش دسامبر تهران چقدر است؟")

    assert response.status == "rate_limited"
    assert response.reply == RATE_LIMIT_REPLY
    assert "محدودیت نرخ" in response.reply
    assert len(repo.traces) == 1
    assert repo.traces[0].status == "rate_limited"
    assert repo.traces[0].error_detail


def test_malformed_json_tool_arguments_self_corrects_with_observation(
    make_orchestrator, stub_runtime_cls
):
    runtime = stub_runtime_cls(
        {"prepare_proforma_draft": lambda _args: {"ok": True, "data": {}}}
    )
    bad_arguments = '{"customer_id": 1, "service_id": '
    llm = ScriptedLLM(
        [
            _tool_response(_call("call_bad", "prepare_proforma_draft", bad_arguments)),
            _final("ببخشید، درخواست را اصلاح کردم."),
        ]
    )
    orchestrator, repo, _runtime = make_orchestrator(llm, tool_runtime=runtime)

    response = orchestrator.chat(USER, "برای آریا گستر پیش‌فاکتور بده")

    assert response.status == "ok"
    assert response.reply == "ببخشید، درخواست را اصلاح کردم."
    assert runtime.calls == []
    assert len(response.tool_calls) == 1
    step = response.tool_calls[0]
    assert step.tool_name == "prepare_proforma_draft"
    assert step.status == "error"
    assert step.error and "Invalid JSON" in step.error
    assert step.arguments == bad_arguments
    assert json.loads(step.result_preview)["error_code"] == "invalid_json_arguments"

    assert len(llm.calls) == 2
    second_messages = llm.calls[1]["messages"]
    tool_message = second_messages[-1]
    assert tool_message["role"] == "tool"
    assert tool_message["tool_call_id"] == "call_bad"
    observation = json.loads(tool_message["content"])
    assert observation["ok"] is False
    assert observation["error_code"] == "invalid_json_arguments"
    assert observation["category"] == "invalid_arguments"

    assert len(repo.traces) == 1
    assert repo.traces[0].status == "ok"
    assert repo.traces[0].tool_calls[0]["tool_name"] == "prepare_proforma_draft"


def test_unknown_tool_self_corrects_with_observation(
    make_orchestrator, stub_runtime_cls
):
    runtime = stub_runtime_cls()
    llm = ScriptedLLM(
        [
            _tool_response(_call("call_unknown", "drop_database", {})),
            _final("ابزار درخواستی موجود نیست؛ از ابزارهای مجاز استفاده می‌کنم."),
        ]
    )
    orchestrator, repo, _runtime = make_orchestrator(llm, tool_runtime=runtime)

    response = orchestrator.chat(USER, "همه چیز را حذف کن")

    assert response.status == "ok"
    assert runtime.calls == []
    assert response.tool_calls[0].tool_name == "drop_database"
    assert response.tool_calls[0].status == "error"
    observation = json.loads(response.tool_calls[0].result_preview)
    assert observation["error_code"] == "unknown_tool"
    tool_message = llm.calls[1]["messages"][-1]
    assert json.loads(tool_message["content"])["error_code"] == "unknown_tool"
    assert repo.traces[0].status == "ok"


def test_forbidden_identity_arguments_blocked_before_tool_runtime(
    make_orchestrator, stub_runtime_cls
):
    runtime = stub_runtime_cls()
    llm = ScriptedLLM(
        [
            _tool_response(
                _call(
                    "call_inject",
                    "prepare_proforma_draft",
                    {
                        "customer_id": 1,
                        "service_id": 1,
                        "qty": 1,
                        "branch": "اصفهان",
                        "user_id": 3,
                    },
                )
            ),
            _final("درخواست رد شد."),
        ]
    )
    orchestrator, repo, _runtime = make_orchestrator(llm, tool_runtime=runtime)

    response = orchestrator.chat(USER, "برای مشتری اصفهان پیش‌فاکتور بده")

    assert response.status == "ok"
    assert runtime.calls == []
    step = response.tool_calls[0]
    assert step.status == "blocked"
    observation = json.loads(step.result_preview)
    assert observation["error_code"] == "forbidden_argument"
    assert observation["category"] == "guardrail_violation"
    assert repo.traces[0].status == "ok"


@pytest.mark.parametrize(
    "bad_call",
    [
        _call("call_bad", "prepare_proforma_draft", "{broken"),
        _call("call_unknown", "no_such_tool", {}),
    ],
)
def test_iteration_budget_exhaustion_fails_cleanly_invalid_output(
    bad_call, make_orchestrator, stub_runtime_cls
):
    runtime = stub_runtime_cls()
    llm = ScriptedLLM([_tool_response(bad_call)])
    orchestrator, repo, _runtime = make_orchestrator(
        llm, tool_runtime=runtime, max_iterations=1
    )

    response = orchestrator.chat(USER, "درخواست نامعتبر")

    assert response.status == "invalid_output"
    assert response.reply == INVALID_OUTPUT_REPLY
    assert response.tool_calls[0].status == "error"
    trace = repo.traces[0]
    assert trace.status == "invalid_output"
    assert trace.error_detail and "iteration budget" in trace.error_detail
    assert [message.role for message in repo.messages] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]


def test_empty_final_response_is_invalid_output(make_orchestrator):
    llm = ScriptedLLM(
        [
            LLMResponse(
                content="   ", tool_calls=[], usage=USAGE, model="mock-model"
            )
        ]
    )
    orchestrator, repo, _runtime = make_orchestrator(llm)

    response = orchestrator.chat(USER, "سلام")

    assert response.status == "invalid_output"
    assert response.reply == INVALID_OUTPUT_REPLY
    assert repo.traces[0].status == "invalid_output"


def test_llm_invalid_output_exception_is_invalid_output(make_orchestrator):
    llm = ScriptedLLM([LLMInvalidOutputError("provider returned empty response")])
    orchestrator, repo, _runtime = make_orchestrator(llm)

    response = orchestrator.chat(USER, "سلام")

    assert response.status == "invalid_output"
    assert response.reply == INVALID_OUTPUT_REPLY
    assert repo.traces[0].status == "invalid_output"
    assert "empty response" in (repo.traces[0].error_detail or "")
