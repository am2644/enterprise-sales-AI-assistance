import json

import pytest

from app.agent.llm_client import LLMResponse, LLMToolCall, TokenUsage
from app.auth.schemas import UserContext

USER = UserContext(
    user_id=1, username="sales_tehran", role="sales", branch="تهران"
)
TOKEN = "11111111-1111-1111-1111-111111111111"
USAGE = TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)


def _final(content: str) -> LLMResponse:
    return LLMResponse(
        content=content, tool_calls=[], usage=USAGE, model="mock-model"
    )


def _call(call_id: str, name: str, arguments) -> LLMToolCall:
    return LLMToolCall(
        id=call_id,
        name=name,
        arguments=json.dumps(arguments, ensure_ascii=False),
    )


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


def _prepare_result(_args):
    return {
        "ok": True,
        "data": {
            "confirmation_token": TOKEN,
            "idempotency_key": "key-1",
            "qty": 10,
            "final_amount_rial": 28_800_000,
        },
    }


def _confirm_result(_args):
    return {
        "ok": True,
        "data": {
            "confirmation_token": TOKEN,
            "idempotency_key": "key-1",
            "already_executed": False,
        },
    }


@pytest.mark.parametrize(
    "prepare_tool,prepare_args",
    [
        (
            "prepare_proforma_draft",
            {
                "customer_id": 1,
                "service_id": 1,
                "users_count": 5,
                "months_count": 2,
                "discount_pct": 10,
            },
        ),
        ("prepare_void_proforma", {"proforma_id": 1}),
    ],
)
def test_same_message_prepare_and_confirm_is_blocked(
    prepare_tool, prepare_args, make_orchestrator, stub_runtime_cls
):
    confirm_called = {"count": 0}

    def confirm_handler(_args):
        confirm_called["count"] += 1
        return _confirm_result(_args)

    runtime = stub_runtime_cls(
        {
            prepare_tool: _prepare_result,
            "confirm_pending_action": confirm_handler,
        }
    )
    llm = ScriptedLLM(
        [
            _tool_response(
                _call("call_prepare", prepare_tool, prepare_args),
                _call(
                    "call_confirm",
                    "confirm_pending_action",
                    {"confirmation_token": TOKEN},
                ),
            ),
            _final("پیش‌نمایش آماده شد؛ لطفاً برای ثبت تأیید کنید."),
        ]
    )
    orchestrator, repo, _runtime = make_orchestrator(llm, tool_runtime=runtime)

    response = orchestrator.chat(USER, "برای آریا گستر پیش‌فاکتور بده")

    assert response.status == "ok"
    assert [call["name"] for call in runtime.calls] == [prepare_tool]
    assert confirm_called["count"] == 0
    assert len(response.tool_calls) == 2
    assert response.tool_calls[0].status == "ok"
    blocked = response.tool_calls[1]
    assert blocked.tool_name == "confirm_pending_action"
    assert blocked.status == "blocked"
    assert blocked.error and "same turn" in blocked.error.lower()
    observation = json.loads(blocked.result_preview)
    assert observation["error_code"] == "same_turn_confirmation_blocked"
    assert observation["category"] == "guardrail_violation"
    trace_entry = repo.traces[0].tool_calls[1]
    assert trace_entry["status"] == "blocked"
    assert trace_entry["error"]


def test_prepare_then_confirm_in_later_iteration_of_same_turn_is_blocked(
    make_orchestrator, stub_runtime_cls
):
    confirm_called = {"count": 0}

    def confirm_handler(_args):
        confirm_called["count"] += 1
        return _confirm_result(_args)

    runtime = stub_runtime_cls(
        {
            "prepare_proforma_draft": _prepare_result,
            "confirm_pending_action": confirm_handler,
        }
    )
    llm = ScriptedLLM(
        [
            _tool_response(
                _call(
                    "call_prepare",
                    "prepare_proforma_draft",
                    {
                        "customer_id": 1,
                        "service_id": 1,
                        "users_count": 5,
                        "months_count": 2,
                        "discount_pct": 10,
                    },
                )
            ),
            _tool_response(
                _call(
                    "call_confirm",
                    "confirm_pending_action",
                    {"confirmation_token": TOKEN},
                )
            ),
            _final("پیش‌نمایش آماده شد؛ لطفاً تأیید کنید."),
        ]
    )
    orchestrator, repo, _runtime = make_orchestrator(llm, tool_runtime=runtime)

    response = orchestrator.chat(USER, "برای آریا گستر پیش‌فاکتور بده")

    assert response.status == "ok"
    assert [call["name"] for call in runtime.calls] == [
        "prepare_proforma_draft"
    ]
    assert confirm_called["count"] == 0
    assert response.tool_calls[0].status == "ok"
    assert response.tool_calls[1].status == "blocked"
    assert (
        json.loads(response.tool_calls[1].result_preview)["error_code"]
        == "same_turn_confirmation_blocked"
    )
    assert repo.traces[0].tool_calls[1]["status"] == "blocked"


def test_confirm_in_subsequent_turn_is_allowed(
    make_orchestrator, stub_runtime_cls
):
    confirm_called = {"count": 0}

    def confirm_handler(_args):
        confirm_called["count"] += 1
        return _confirm_result(_args)

    runtime = stub_runtime_cls(
        {
            "prepare_proforma_draft": _prepare_result,
            "confirm_pending_action": confirm_handler,
        }
    )
    llm = ScriptedLLM(
        [
            _tool_response(
                _call(
                    "call_prepare",
                    "prepare_proforma_draft",
                    {
                        "customer_id": 1,
                        "service_id": 1,
                        "users_count": 5,
                        "months_count": 2,
                        "discount_pct": 10,
                    },
                )
            ),
            _final("پیش‌نمایش آماده شد؛ لطفاً تأیید کنید."),
            _tool_response(
                _call(
                    "call_confirm",
                    "confirm_pending_action",
                    {"confirmation_token": TOKEN},
                )
            ),
            _final("پیش‌فاکتور با موفقیت ثبت شد."),
        ]
    )
    orchestrator, repo, _runtime = make_orchestrator(llm, tool_runtime=runtime)

    first = orchestrator.chat(USER, "برای آریا گستر پیش‌فاکتور بده")
    assert first.status == "ok"
    assert confirm_called["count"] == 0

    second = orchestrator.chat(
        USER, "تأیید می‌کنم", conversation_id=first.conversation_id
    )
    assert second.status == "ok"
    assert second.reply == "پیش‌فاکتور با موفقیت ثبت شد."
    assert confirm_called["count"] == 1
    assert [call["name"] for call in runtime.calls] == [
        "prepare_proforma_draft",
        "confirm_pending_action",
    ]
    assert second.tool_calls[0].status == "ok"
    assert second.tool_calls[0].error is None
    assert len(repo.traces) == 2
    assert all(trace.status == "ok" for trace in repo.traces)
