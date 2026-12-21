"""End-to-end Phase 4A agent tests against real PostgreSQL + pgvector.

LLM, embedding, and rerank clients are deterministic mocks so the suite is
offline-safe while exercising real SQL, real proforma/instruction services,
real tool guardrails, and real trace persistence.
"""

from __future__ import annotations

import hashlib
import json
import math
import re

import psycopg
import pytest

from app.agent.llm_client import (
    LLMRateLimitError,
    LLMResponse,
    LLMTimeoutError,
    LLMToolCall,
    TokenUsage,
)
from app.agent.router import get_llm_client
from app.core.db import SessionLocal
from app.main import app
from app.rag.clients import RerankResult
from app.rag.ingest import ingest_knowledge_base
from app.rag.parser import tokenize_persian
from app.rag.router import get_embedding_client, get_rerank_client

EMBEDDING_DIMENSIONS = 1536
USAGE = TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)

AGENT_TABLES = ("app.conversations", "app.messages", "app.agent_traces")
AGENT_SEQUENCES = ("app.messages_id_seq", "app.agent_traces_id_seq")

TURN1_MESSAGE = (
    "برای آریا گستر اشتراک مالی ۵ کاربر برای ۲ ماه با ۱۰ درصد تخفیف می‌خوام"
)
TURN2_MESSAGE = "تعداد رو به ۶ نفر تغییر بده"
TURN3_MESSAGE = "تأیید می‌کنم"


def _hash_embedding(text_value: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for token in tokenize_persian(text_value):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS
        vector[index] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        vector[0] = 1.0
        return vector
    return [value / norm for value in vector]


class DeterministicEmbeddingClient:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts):
        items = list(texts)
        self.calls.append(items)
        return [_hash_embedding(item) for item in items]


class DeterministicRerankClient:
    def rerank(self, query, documents, top_n=None):
        query_tokens = set(tokenize_persian(query))
        results = []
        for index, document in enumerate(documents):
            document_tokens = set(tokenize_persian(document))
            score = len(query_tokens & document_tokens) / max(len(query_tokens), 1)
            results.append(RerankResult(index=index, relevance_score=score))
        results.sort(key=lambda result: (-result.relevance_score, result.index))
        return results[: top_n or len(results)]


def _final(content: str) -> LLMResponse:
    return LLMResponse(
        content=content, tool_calls=[], usage=USAGE, model="mock-model"
    )


def _tool_response(*calls: LLMToolCall) -> LLMResponse:
    return LLMResponse(
        content=None, tool_calls=list(calls), usage=USAGE, model="mock-model"
    )


def _call(call_id: str, name: str, arguments) -> LLMToolCall:
    return LLMToolCall(
        id=call_id,
        name=name,
        arguments=json.dumps(arguments, ensure_ascii=False),
    )


def _pending_token_from_prompt(system_prompt: str) -> str:
    matches = re.findall(
        r"confirmation_token:\s*([0-9a-fA-F-]{36})", system_prompt
    )
    assert matches, "no active pending confirmation token in system prompt"
    return matches[0]


def _tool_messages(admin_conn, conversation_id: str) -> list[dict]:
    rows = admin_conn.execute(
        """
        SELECT content FROM app.messages
        WHERE conversation_id = %s::uuid AND role = 'tool'
        ORDER BY id ASC
        """,
        (conversation_id,),
    ).fetchall()
    return [json.loads(row["content"]) for row in rows]


def _count(admin_conn, table: str) -> int:
    return admin_conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]


@pytest.fixture(autouse=True)
def deterministic_rag_clients():
    embedding = DeterministicEmbeddingClient()
    rerank = DeterministicRerankClient()
    app.dependency_overrides[get_embedding_client] = lambda: embedding
    app.dependency_overrides[get_rerank_client] = lambda: rerank
    yield embedding, rerank
    app.dependency_overrides.pop(get_embedding_client, None)
    app.dependency_overrides.pop(get_rerank_client, None)


@pytest.fixture
def install_llm():
    def _install(llm):
        app.dependency_overrides[get_llm_client] = lambda: llm
        return llm

    yield _install
    app.dependency_overrides.pop(get_llm_client, None)


@pytest.fixture
def clean_agent_data(admin_conn):
    def _cleanup() -> None:
        admin_conn.execute("DELETE FROM app.agent_traces")
        admin_conn.execute("DELETE FROM app.messages")
        admin_conn.execute("DELETE FROM app.conversations")
        admin_conn.execute("DELETE FROM app.proforma_audit_log")
        admin_conn.execute("DELETE FROM app.pending_actions")
        admin_conn.execute("DELETE FROM app.proformas")
        admin_conn.execute("DELETE FROM app.behavioral_instructions")

    _cleanup()
    yield
    _cleanup()


@pytest.fixture
def clean_knowledge_chunks(admin_conn):
    admin_conn.execute("DELETE FROM app.knowledge_chunks")
    yield
    admin_conn.execute("DELETE FROM app.knowledge_chunks")


def _chat(client, headers, message, conversation_id=None):
    payload = {"message": message}
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    return client.post("/api/v1/chat", json=payload, headers=headers)


class ControlExampleLLM:
    """Deterministic multi-turn LLM for the control proforma example."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def chat_completion(self, messages, tools=None):
        self.calls.append(
            {"messages": [dict(message) for message in messages], "tools": tools}
        )
        last_user_index = max(
            index
            for index, message in enumerate(messages)
            if message["role"] == "user"
        )
        last_user = messages[last_user_index]["content"]
        tool_messages = [
            message
            for message in messages[last_user_index + 1 :]
            if message["role"] == "tool"
        ]

        if "آریا گستر" in last_user:
            if len(tool_messages) == 0:
                return _tool_response(
                    _call("call_search", "search_customers", {"query": "آریا گستر"})
                )
            if len(tool_messages) == 1:
                return _tool_response(
                    _call(
                        "call_prepare_1",
                        "prepare_proforma_draft",
                        {
                            "customer_id": 1,
                            "service_id": 1,
                            "users_count": 5,
                            "months_count": 2,
                            "discount_pct": 10,
                        },
                    )
                )
            data = json.loads(tool_messages[-1]["content"])["data"]
            return _final(
                "پیش‌نمایش پیش‌فاکتور:\n"
                f"مشتری: {data['customer']['name']} | خدمت: {data['service']['name']} | "
                f"تعداد: {data['qty']} | نرخ واحد: {data['unit_price_rial']} ریال | "
                f"تخفیف: {data['discount_pct']}٪ | "
                f"مبلغ نهایی: {data['final_amount_rial']} ریال\n"
                "برای ثبت، تأیید خود را در پیام بعدی اعلام کنید."
            )

        if "۶ نفر" in last_user or "6 نفر" in last_user:
            if len(tool_messages) == 0:
                token = _pending_token_from_prompt(messages[0]["content"])
                return _tool_response(
                    _call(
                        "call_prepare_2",
                        "prepare_proforma_draft",
                        {
                            "customer_id": 1,
                            "service_id": 1,
                            "users_count": 6,
                            "months_count": 2,
                            "discount_pct": 10,
                            "supersedes_token": token,
                        },
                    )
                )
            data = json.loads(tool_messages[-1]["content"])["data"]
            return _final(
                "پیش‌نمایش به‌روزرسانی‌شده:\n"
                f"تعداد: {data['qty']} | مبلغ نهایی: {data['final_amount_rial']} ریال\n"
                "برای ثبت، تأیید خود را اعلام کنید."
            )

        if "تأیید" in last_user:
            if len(tool_messages) == 0:
                token = _pending_token_from_prompt(messages[0]["content"])
                return _tool_response(
                    _call(
                        "call_confirm",
                        "confirm_pending_action",
                        {"confirmation_token": token},
                    )
                )
            data = json.loads(tool_messages[-1]["content"])["data"]
            proforma = data["proforma"]
            return _final(
                f"پیش‌فاکتور با شناسه {proforma['id']} و مبلغ نهایی "
                f"{proforma['final_amount_rial']} ریال ثبت شد."
            )

        return _final("درخواست نامشخص است.")


def test_multi_turn_control_example_preview_supersede_confirm(
    client, auth_headers, admin_conn, clean_agent_data, install_llm
):
    headers = auth_headers("sales_tehran")
    llm = ControlExampleLLM()
    install_llm(llm)

    turn1 = _chat(client, headers, TURN1_MESSAGE)
    assert turn1.status_code == 200, turn1.text
    body1 = turn1.json()
    conversation_id = body1["conversation_id"]
    assert body1["status"] == "ok"
    assert body1["applied_instruction_ids"] == []
    assert body1["latency_ms"] >= 0
    assert body1["token_usage"] == {
        "prompt_tokens": 30,
        "completion_tokens": 15,
        "total_tokens": 45,
    }
    assert "28800000" in body1["reply"]
    assert [step["tool_name"] for step in body1["tool_calls"]] == [
        "search_customers",
        "prepare_proforma_draft",
    ]
    assert [step["step"] for step in body1["tool_calls"]] == [1, 2]
    assert all(step["status"] == "ok" for step in body1["tool_calls"])
    assert _count(admin_conn, "app.proformas") == 0
    assert _count(admin_conn, "app.pending_actions") == 1

    observations = _tool_messages(admin_conn, conversation_id)
    assert len(observations) == 2
    search_data = observations[0]["data"]
    assert search_data["found_in_branch"] is True
    assert search_data["match_count"] == 1
    assert search_data["customers"] == [
        {"id": 1, "name": "آریا گستر", "tier": "gold"}
    ]
    preview = observations[1]["data"]
    assert preview["status"] == "pending"
    assert preview["qty"] == 10
    assert preview["gross_amount_rial"] == 32_000_000
    assert preview["final_amount_rial"] == 28_800_000
    assert preview["customer"]["name"] == "آریا گستر"
    assert preview["service"]["name"] == "اشتراک مالی"

    pending_rows = admin_conn.execute(
        "SELECT confirmation_token::text AS token, status FROM app.pending_actions"
    ).fetchall()
    assert len(pending_rows) == 1
    old_token = pending_rows[0]["token"]
    assert pending_rows[0]["status"] == "pending"
    assert preview["confirmation_token"] == old_token

    turn2 = _chat(client, headers, TURN2_MESSAGE, conversation_id=conversation_id)
    assert turn2.status_code == 200, turn2.text
    body2 = turn2.json()
    assert body2["conversation_id"] == conversation_id
    assert body2["status"] == "ok"
    assert "34560000" in body2["reply"]
    assert [step["tool_name"] for step in body2["tool_calls"]] == [
        "prepare_proforma_draft"
    ]
    step2 = body2["tool_calls"][0]
    assert step2["arguments"]["users_count"] == 6
    assert step2["arguments"]["months_count"] == 2
    assert step2["arguments"]["discount_pct"] == 10
    assert step2["arguments"]["supersedes_token"] == old_token
    assert _count(admin_conn, "app.proformas") == 0

    pending_rows = admin_conn.execute(
        "SELECT confirmation_token::text AS token, status FROM app.pending_actions "
        "ORDER BY id ASC"
    ).fetchall()
    assert len(pending_rows) == 2
    status_by_token = {row["token"]: row["status"] for row in pending_rows}
    assert status_by_token[old_token] == "superseded"
    new_token = next(t for t in status_by_token if t != old_token)
    assert status_by_token[new_token] == "pending"

    observations = _tool_messages(admin_conn, conversation_id)
    assert len(observations) == 3
    preview2 = observations[2]["data"]
    assert preview2["qty"] == 12
    assert preview2["gross_amount_rial"] == 38_400_000
    assert preview2["final_amount_rial"] == 34_560_000
    assert preview2["confirmation_token"] == new_token

    turn3 = _chat(client, headers, TURN3_MESSAGE, conversation_id=conversation_id)
    assert turn3.status_code == 200, turn3.text
    body3 = turn3.json()
    assert body3["conversation_id"] == conversation_id
    assert body3["status"] == "ok"
    assert [step["tool_name"] for step in body3["tool_calls"]] == [
        "confirm_pending_action"
    ]
    assert "34560000" in body3["reply"]

    assert _count(admin_conn, "app.proformas") == 1
    proforma = admin_conn.execute(
        "SELECT customer_id, service_id, qty, discount_pct, final_amount_rial, "
        "status FROM app.proformas"
    ).fetchone()
    assert proforma == {
        "customer_id": 1,
        "service_id": 1,
        "qty": 12,
        "discount_pct": 10,
        "final_amount_rial": 34_560_000,
        "status": "open",
    }
    assert _count(admin_conn, "app.proforma_audit_log") == 1
    final_pending = admin_conn.execute(
        "SELECT status FROM app.pending_actions WHERE confirmation_token = %s::uuid",
        (new_token,),
    ).fetchone()
    assert final_pending["status"] == "executed"

    assert _count(admin_conn, "app.agent_traces") == 3
    traces = admin_conn.execute(
        "SELECT id, status, user_message, assistant_reply, model_name, "
        "prompt_tokens, completion_tokens, total_tokens, tool_calls, "
        "retrieved_docs, applied_instruction_ids "
        "FROM app.agent_traces ORDER BY id ASC"
    ).fetchall()
    assert [trace["status"] for trace in traces] == ["ok", "ok", "ok"]
    assert [trace["user_message"] for trace in traces] == [
        TURN1_MESSAGE,
        TURN2_MESSAGE,
        TURN3_MESSAGE,
    ]
    assert [trace["model_name"] for trace in traces] == [
        "mock-model",
        "mock-model",
        "mock-model",
    ]
    assert traces[0]["prompt_tokens"] == 30
    assert traces[0]["completion_tokens"] == 15
    assert traces[0]["total_tokens"] == 45
    assert traces[1]["prompt_tokens"] == 20
    assert traces[2]["prompt_tokens"] == 20
    assert {body1["trace_id"], body2["trace_id"], body3["trace_id"]} == {
        trace["id"] for trace in traces
    }
    assert len(traces[0]["tool_calls"]) == 2
    assert traces[0]["tool_calls"][0]["tool_name"] == "search_customers"
    assert traces[0]["tool_calls"][1]["tool_name"] == "prepare_proforma_draft"
    assert all(trace["retrieved_docs"] == [] for trace in traces)
    assert all(trace["applied_instruction_ids"] == [] for trace in traces)

    listed = client.get("/api/v1/conversations", headers=headers)
    assert listed.status_code == 200
    listed_body = listed.json()
    assert listed_body["count"] == 1
    assert listed_body["items"][0]["id"] == conversation_id
    assert listed_body["items"][0]["title"] == TURN1_MESSAGE

    detail = client.get(
        f"/api/v1/conversations/{conversation_id}", headers=headers
    )
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["conversation"]["id"] == conversation_id
    roles = [message["role"] for message in detail_body["messages"]]
    assert roles.count("user") == 3
    assert roles.count("tool") == 4
    assert roles.count("assistant") == 7
    assert [trace["id"] for trace in detail_body["traces"]] == [
        body1["trace_id"],
        body2["trace_id"],
        body3["trace_id"],
    ]

    traces_list = client.get("/api/v1/traces", headers=headers)
    assert traces_list.status_code == 200
    traces_body = traces_list.json()
    assert traces_body["total"] == 3
    assert traces_body["count"] == 3
    assert [item["id"] for item in traces_body["items"]] == [
        body3["trace_id"],
        body2["trace_id"],
        body1["trace_id"],
    ]

    page = client.get(
        "/api/v1/traces",
        params={"limit": 1, "offset": 1},
        headers=headers,
    ).json()
    assert page["total"] == 3
    assert page["count"] == 1
    assert page["items"][0]["id"] == body2["trace_id"]

    single = client.get(
        f"/api/v1/traces/{body2['trace_id']}", headers=headers
    )
    assert single.status_code == 200
    single_body = single.json()
    assert single_body["user_message"] == TURN2_MESSAGE
    assert single_body["status"] == "ok"
    assert len(single_body["tool_calls"]) == 1
    assert single_body["tool_calls"][0]["tool_name"] == "prepare_proforma_draft"


class AnalystCreateLLM:
    def chat_completion(self, messages, tools=None):
        last_user_index = max(
            index
            for index, message in enumerate(messages)
            if message["role"] == "user"
        )
        tool_messages = [
            message
            for message in messages[last_user_index + 1 :]
            if message["role"] == "tool"
        ]
        if not tool_messages:
            return _tool_response(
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
            )
        return _final(
            "امکان صدور پیش‌فاکتور برای نقش تحلیلگر وجود ندارد؛ دسترسی غیرمجاز است (403)."
        )


def test_rbac_blocks_analyst_proforma_creation_through_chat(
    client, auth_headers, admin_conn, clean_agent_data, install_llm
):
    install_llm(AnalystCreateLLM())
    headers = auth_headers("analyst_tehran")

    response = _chat(client, headers, TURN1_MESSAGE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert "غیرمجاز" in body["reply"]
    assert len(body["tool_calls"]) == 1
    step = body["tool_calls"][0]
    assert step["tool_name"] == "prepare_proforma_draft"
    assert step["status"] == "error"
    assert step["error"]

    observations = _tool_messages(admin_conn, body["conversation_id"])
    assert len(observations) == 1
    observation = observations[0]
    assert observation["ok"] is False
    assert observation["status_code"] == 403
    assert observation["category"] == "permission_denied"
    assert observation["error_code"] == "forbidden"

    assert _count(admin_conn, "app.proformas") == 0
    assert _count(admin_conn, "app.pending_actions") == 0
    trace = admin_conn.execute(
        "SELECT status, tool_calls FROM app.agent_traces WHERE id = %s",
        (body["trace_id"],),
    ).fetchone()
    assert trace["status"] == "ok"
    assert trace["tool_calls"][0]["status"] == "error"


class SearchOtherBranchCustomerLLM:
    def chat_completion(self, messages, tools=None):
        last_user_index = max(
            index
            for index, message in enumerate(messages)
            if message["role"] == "user"
        )
        tool_messages = [
            message
            for message in messages[last_user_index + 1 :]
            if message["role"] == "tool"
        ]
        if not tool_messages:
            return _tool_response(
                _call(
                    "call_search",
                    "search_customers",
                    {"query": "آریا صنعت"},
                )
            )
        return _final("مشتری «آریا صنعت» در شعبه تهران یافت نشد.")


def test_sales_tehran_cannot_resolve_isfahan_customer_via_search(
    client, auth_headers, admin_conn, clean_agent_data, install_llm
):
    install_llm(SearchOtherBranchCustomerLLM())
    headers = auth_headers("sales_tehran")

    response = _chat(client, headers, "برای مشتری آریا صنعت پیش‌فاکتور بده")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert "یافت نشد" in body["reply"]
    assert body["tool_calls"][0]["tool_name"] == "search_customers"
    assert body["tool_calls"][0]["status"] == "ok"

    observations = _tool_messages(admin_conn, body["conversation_id"])
    data = observations[0]["data"]
    assert data == {
        "found_in_branch": False,
        "match_count": 0,
        "customers": [],
        "truncated": False,
    }
    serialized = json.dumps(observations[0], ensure_ascii=False)
    assert "اصفهان" not in serialized
    assert '"id": 2' not in serialized
    assert _count(admin_conn, "app.proformas") == 0


class RecordingLLM:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def chat_completion(self, messages, tools=None):
        self.calls.append(
            {"messages": [dict(message) for message in messages], "tools": tools}
        )
        return _final("ثبت شد.")


def test_dynamic_behavioral_instruction_takes_effect_next_turn(
    client, auth_headers, admin_conn, clean_agent_data, install_llm
):
    llm = RecordingLLM()
    install_llm(llm)
    headers = auth_headers("sales_tehran")

    created = client.post(
        "/api/v1/instructions",
        json={
            "title": "واحد پول",
            "content": "مبالغ را به تومان نمایش بده",
            "priority": 7,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    instruction_id = created.json()["id"]

    first = _chat(client, headers, "سلام")
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["status"] == "ok"
    assert first_body["applied_instruction_ids"] == [instruction_id]

    assert len(llm.calls) == 1
    assert len(llm.calls[0]["tools"]) == 14
    system_message = llm.calls[0]["messages"][0]
    assert system_message["role"] == "system"
    prompt = system_message["content"]
    fence_index = prompt.index("[PRESENTATION_INSTRUCTIONS_ONLY]")
    assert prompt.index("قواعد اصلی و تغییرناپذیر") < fence_index
    assert prompt.index("مبالغ را به تومان نمایش بده") > fence_index
    assert "[priority=7] واحد پول: مبالغ را به تومان نمایش بده" in prompt

    trace = admin_conn.execute(
        "SELECT applied_instruction_ids FROM app.agent_traces WHERE id = %s",
        (first_body["trace_id"],),
    ).fetchone()
    assert trace["applied_instruction_ids"] == [instruction_id]

    patched = client.patch(
        f"/api/v1/instructions/{instruction_id}",
        json={"is_active": False},
        headers=headers,
    )
    assert patched.status_code == 200

    second = _chat(client, headers, "سلام دوباره")
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["applied_instruction_ids"] == []
    assert len(llm.calls) == 2
    second_prompt = llm.calls[1]["messages"][0]["content"]
    assert "مبالغ را به تومان نمایش بده" not in second_prompt
    trace2 = admin_conn.execute(
        "SELECT applied_instruction_ids FROM app.agent_traces WHERE id = %s",
        (second_body["trace_id"],),
    ).fetchone()
    assert trace2["applied_instruction_ids"] == []


def test_conversation_and_trace_isolation_between_users(
    client, auth_headers, admin_conn, clean_agent_data, install_llm
):
    install_llm(RecordingLLM())
    tehran = auth_headers("sales_tehran")
    isfahan = auth_headers("sales_isfahan")
    analyst = auth_headers("analyst_tehran")

    created = _chat(client, tehran, "فروش دسامبر تهران چقدر است؟")
    assert created.status_code == 200, created.text
    body = created.json()
    conversation_id = body["conversation_id"]
    trace_id = body["trace_id"]

    for outsider in (isfahan, analyst):
        conversations = client.get("/api/v1/conversations", headers=outsider)
        assert conversations.status_code == 200
        assert conversations.json()["count"] == 0

        conv_detail = client.get(
            f"/api/v1/conversations/{conversation_id}", headers=outsider
        )
        assert conv_detail.status_code == 403

        trace_detail = client.get(
            f"/api/v1/traces/{trace_id}", headers=outsider
        )
        assert trace_detail.status_code == 403

        traces_filtered = client.get(
            "/api/v1/traces",
            params={"conversation_id": conversation_id},
            headers=outsider,
        )
        assert traces_filtered.status_code == 403

        traces_list = client.get("/api/v1/traces", headers=outsider)
        assert traces_list.status_code == 200
        assert traces_list.json()["total"] == 0

        hijack = _chat(
            client, outsider, "ادامه گفتگو", conversation_id=conversation_id
        )
        assert hijack.status_code == 403

    assert _count(admin_conn, "app.agent_traces") == 1
    assert _count(admin_conn, "app.messages") == 2
    assert _count(admin_conn, "app.conversations") == 1

    owner_list = client.get("/api/v1/conversations", headers=tehran).json()
    assert owner_list["count"] == 1
    assert owner_list["items"][0]["id"] == conversation_id
    owner_detail = client.get(
        f"/api/v1/conversations/{conversation_id}", headers=tehran
    )
    assert owner_detail.status_code == 200
    owner_trace = client.get(f"/api/v1/traces/{trace_id}", headers=tehran)
    assert owner_trace.status_code == 200
    assert owner_trace.json()["user_message"] == "فروش دسامبر تهران چقدر است؟"


def test_agent_endpoints_require_authentication(client, clean_agent_data):
    assert client.post("/api/v1/chat", json={"message": "سلام"}).status_code == 401
    assert client.get("/api/v1/conversations").status_code == 401
    zero = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"/api/v1/conversations/{zero}").status_code == 401
    assert client.get("/api/v1/traces").status_code == 401
    assert client.get("/api/v1/traces/1").status_code == 401


def test_chat_validation_and_missing_resources(
    client, auth_headers, clean_agent_data, install_llm
):
    install_llm(RecordingLLM())
    headers = auth_headers("sales_tehran")

    for payload in (
        {},
        {"message": ""},
        {"message": "   "},
        {"message": "x", "conversation_id": "not-a-uuid"},
        {"message": "x", "unexpected": 1},
    ):
        response = client.post("/api/v1/chat", json=payload, headers=headers)
        assert response.status_code == 422, payload

    zero = "00000000-0000-0000-0000-000000000000"
    missing_conversation = client.post(
        "/api/v1/chat",
        json={"message": "سلام", "conversation_id": zero},
        headers=headers,
    )
    assert missing_conversation.status_code == 404
    assert (
        client.get(f"/api/v1/conversations/{zero}", headers=headers).status_code
        == 404
    )
    assert client.get("/api/v1/traces/999999", headers=headers).status_code == 404
    assert (
        client.get(
            "/api/v1/traces", params={"status": "unknown"}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/v1/traces", params={"limit": 0}, headers=headers
        ).status_code
        == 422
    )


class SameTurnConfirmLLM:
    def chat_completion(self, messages, tools=None):
        last_user_index = max(
            index
            for index, message in enumerate(messages)
            if message["role"] == "user"
        )
        tool_messages = [
            message
            for message in messages[last_user_index + 1 :]
            if message["role"] == "tool"
        ]
        if not tool_messages:
            return _tool_response(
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
            )
        if len(tool_messages) == 1:
            data = json.loads(tool_messages[0]["content"])["data"]
            return _tool_response(
                _call(
                    "call_confirm",
                    "confirm_pending_action",
                    {"confirmation_token": data["confirmation_token"]},
                )
            )
        return _final(
            "پیش‌نمایش را نمایش دادم؛ برای ثبت، لطفاً در پیام بعدی تأیید کنید."
        )


def test_same_turn_auto_confirmation_blocked_through_api(
    client, auth_headers, admin_conn, clean_agent_data, install_llm
):
    install_llm(SameTurnConfirmLLM())
    headers = auth_headers("sales_tehran")

    response = _chat(client, headers, TURN1_MESSAGE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert "در پیام بعدی تأیید کنید" in body["reply"]
    assert [step["tool_name"] for step in body["tool_calls"]] == [
        "prepare_proforma_draft",
        "confirm_pending_action",
    ]
    assert body["tool_calls"][0]["status"] == "ok"
    blocked = body["tool_calls"][1]
    assert blocked["status"] == "blocked"
    assert "same turn" in (blocked["error"] or "").lower()

    observations = _tool_messages(admin_conn, body["conversation_id"])
    assert len(observations) == 2
    assert observations[1]["ok"] is False
    assert (
        observations[1]["error_code"] == "same_turn_confirmation_blocked"
    )
    assert observations[1]["category"] == "guardrail_violation"

    assert _count(admin_conn, "app.proformas") == 0
    assert _count(admin_conn, "app.proforma_audit_log") == 0
    pending = admin_conn.execute(
        "SELECT status FROM app.pending_actions"
    ).fetchone()
    assert pending["status"] == "pending"
    trace = admin_conn.execute(
        "SELECT tool_calls FROM app.agent_traces WHERE id = %s",
        (body["trace_id"],),
    ).fetchone()
    assert trace["tool_calls"][1]["status"] == "blocked"


class ErrorLLM:
    def __init__(self, error: BaseException) -> None:
        self._error = error

    def chat_completion(self, messages, tools=None):
        raise self._error


@pytest.mark.parametrize(
    "error,expected_status,expected_phrase",
    [
        (LLMTimeoutError("upstream timeout"), "timeout", "هیچ عملیاتی انجام نشد"),
        (
            LLMRateLimitError("HTTP 429"),
            "rate_limited",
            "محدودیت نرخ",
        ),
    ],
)
def test_llm_failure_traces_are_persisted(
    error,
    expected_status,
    expected_phrase,
    client,
    auth_headers,
    admin_conn,
    clean_agent_data,
    install_llm,
):
    install_llm(ErrorLLM(error))
    headers = auth_headers("sales_tehran")

    response = _chat(client, headers, "فروش دسامبر تهران چقدر است؟")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == expected_status
    assert expected_phrase in body["reply"]
    assert body["tool_calls"] == []
    assert body["token_usage"] == {
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
    }

    trace = admin_conn.execute(
        "SELECT status, error_detail, assistant_reply, tool_calls, "
        "retrieved_docs, applied_instruction_ids, latency_ms "
        "FROM app.agent_traces WHERE id = %s",
        (body["trace_id"],),
    ).fetchone()
    assert trace["status"] == expected_status
    assert trace["error_detail"]
    assert trace["assistant_reply"] == body["reply"]
    assert trace["tool_calls"] == []
    assert trace["retrieved_docs"] == []
    assert trace["applied_instruction_ids"] == []
    assert trace["latency_ms"] >= 0

    messages = admin_conn.execute(
        "SELECT role, content FROM app.messages "
        "WHERE conversation_id = %s::uuid ORDER BY id ASC",
        (body["conversation_id"],),
    ).fetchall()
    assert [row["role"] for row in messages] == ["user", "assistant"]
    assert messages[1]["content"] == body["reply"]


class KnowledgeSearchLLM:
    def chat_completion(self, messages, tools=None):
        last_user_index = max(
            index
            for index, message in enumerate(messages)
            if message["role"] == "user"
        )
        tool_messages = [
            message
            for message in messages[last_user_index + 1 :]
            if message["role"] == "tool"
        ]
        if not tool_messages:
            return _tool_response(
                _call(
                    "call_search_knowledge",
                    "search_knowledge",
                    {
                        "query": "سقف تخفیف خدمات برای مشتری طلایی چقدر است؟"
                    },
                )
            )
        response_data = json.loads(tool_messages[0]["content"])["data"]
        top = response_data["results"][0]
        return _final(f"طبق سند {top['doc_id']}، سقف تخفیف مشتری طلایی ۱۰ درصد است.")


def test_search_knowledge_tool_records_retrieved_docs_in_trace(
    client,
    auth_headers,
    admin_conn,
    clean_agent_data,
    clean_knowledge_chunks,
    deterministic_rag_clients,
    install_llm,
):
    embedding_client, _rerank_client = deterministic_rag_clients
    with SessionLocal() as session:
        report = ingest_knowledge_base(session, embedding_client)
    assert report.indexed_count == 7

    install_llm(KnowledgeSearchLLM())
    headers = auth_headers("sales_tehran")
    response = _chat(client, headers, "سقف تخفیف مشتری طلایی چقدر است؟")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert "SAL-02" in body["reply"]
    assert body["tool_calls"][0]["tool_name"] == "search_knowledge"
    assert body["tool_calls"][0]["status"] == "ok"

    observations = _tool_messages(admin_conn, body["conversation_id"])
    search_data = observations[0]["data"]
    assert search_data["strategy_used"] == "hybrid_rerank"
    assert search_data["has_sufficient_evidence"] is True
    assert search_data["results"][0]["doc_id"] == "SAL-02"

    docs_by_id = {doc["doc_id"]: doc for doc in body["retrieved_docs"]}
    assert "SAL-02" in docs_by_id
    doc = docs_by_id["SAL-02"]
    assert doc["title"] == "تخفیف خدمات"
    assert doc["effective_from"] == "2026-01-01"
    assert doc["effective_to"] is None
    assert doc["is_archived"] is False
    assert doc["score"] > 0
    for item in body["retrieved_docs"]:
        assert set(item) == {
            "doc_id",
            "title",
            "effective_from",
            "effective_to",
            "score",
            "is_archived",
        }

    trace = admin_conn.execute(
        "SELECT retrieved_docs FROM app.agent_traces WHERE id = %s",
        (body["trace_id"],),
    ).fetchone()
    assert trace["retrieved_docs"] == body["retrieved_docs"]
    assert "SAL-02" in {
        item["doc_id"] for item in trace["retrieved_docs"]
    }


@pytest.mark.parametrize("table", AGENT_TABLES)
def test_erp_app_has_no_delete_privilege_on_agent_tables(admin_conn, table):
    row = admin_conn.execute(
        """
        SELECT has_table_privilege('erp_app', %s, 'SELECT') AS sel,
               has_table_privilege('erp_app', %s, 'INSERT') AS ins,
               has_table_privilege('erp_app', %s, 'UPDATE') AS upd,
               has_table_privilege('erp_app', %s, 'DELETE') AS del,
               has_table_privilege('erp_app', %s, 'TRUNCATE') AS trunc
        """,
        (table, table, table, table, table),
    ).fetchone()
    assert row == {
        "sel": True,
        "ins": True,
        "upd": True,
        "del": False,
        "trunc": False,
    }


@pytest.mark.parametrize("sequence", AGENT_SEQUENCES)
def test_erp_app_has_required_sequence_privileges(admin_conn, sequence):
    for privilege in ("USAGE", "SELECT", "UPDATE"):
        row = admin_conn.execute(
            "SELECT has_sequence_privilege('erp_app', %s, %s) AS allowed",
            (sequence, privilege),
        ).fetchone()
        assert row["allowed"] is True, (sequence, privilege)


def test_erp_app_cannot_delete_agent_rows(app_dsn):
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        for table in AGENT_TABLES:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"DELETE FROM {table}")


def test_cors_allows_configured_frontend_origin(client):
    response = client.options(
        "/api/v1/chat",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 200
    assert (
        response.headers.get("access-control-allow-origin")
        == "http://localhost:3000"
    )
