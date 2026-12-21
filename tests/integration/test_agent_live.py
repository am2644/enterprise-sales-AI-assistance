"""Live LLM smoke tests (skipped automatically when LLM_API_KEY is not set).

Run with a configured LLM_API_KEY (or OPENAI_API_KEY / AVALAI_API_KEY):
    uv run pytest -m live tests/integration/test_agent_live.py -v
"""

from __future__ import annotations

import re

import pytest

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.rag.clients import build_embedding_client
from app.rag.ingest import ingest_knowledge_base

_LIVE_API_KEY = get_settings().resolved_llm_api_key

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not _LIVE_API_KEY,
        reason="LLM_API_KEY is not configured",
    ),
]

_PERSIAN_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
)


def _digit_text(text: str) -> str:
    translated = text.translate(_PERSIAN_DIGITS)
    return re.sub(r"(?<=\d)[,٬،](?=\d)", "", translated)


@pytest.fixture(scope="module")
def live_knowledge_base():
    settings = get_settings()
    embedding_client = build_embedding_client(settings)
    with SessionLocal() as session:
        report = ingest_knowledge_base(session, embedding_client, force=True)
    assert report.indexed_count == 7
    return report


@pytest.fixture
def clean_live_agent_data(admin_conn):
    def _cleanup() -> None:
        admin_conn.execute("DELETE FROM app.agent_traces")
        admin_conn.execute("DELETE FROM app.messages")
        admin_conn.execute("DELETE FROM app.conversations")
        admin_conn.execute("DELETE FROM app.behavioral_instructions")

    _cleanup()
    yield
    _cleanup()


def test_live_net_sales_december_tehran_with_fin01_citation(
    client,
    auth_headers,
    clean_live_agent_data,
    live_knowledge_base,
):
    response = client.post(
        "/api/v1/chat",
        json={
            "message": (
                "فروش خالص شعبه تهران در دسامبر ۲۰۲۶ "
                "(از ۲۰۲۶-۱۲-۰۱ تا ۲۰۲۶-۱۲-۳۱) چقدر است؟ "
                "لطفاً سند سیاست مربوط به مبنای فروش را هم ذکر کن."
            )
        },
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok", body
    normalized_reply = _digit_text(body["reply"])
    assert "20147930000" in normalized_reply, body["reply"]
    assert "FIN-01" in body["reply"], body["reply"]
    tool_names = [step["tool_name"] for step in body["tool_calls"]]
    assert "get_net_sales" in tool_names
    assert "FIN-01" in {
        doc["doc_id"] for doc in body["retrieved_docs"]
    }
    assert body["applied_instruction_ids"] == []

    trace = client.get(
        f"/api/v1/traces/{body['trace_id']}",
        headers=auth_headers("sales_tehran"),
    )
    assert trace.status_code == 200
    assert trace.json()["status"] == "ok"
    assert trace.json()["user_message"]


def test_live_gold_discount_cap_2025_vs_today_with_sal01_and_sal02(
    client,
    auth_headers,
    clean_live_agent_data,
    live_knowledge_base,
):
    response = client.post(
        "/api/v1/chat",
        json={
            "message": (
                "سقف تخفیف مشتری طلایی در سال ۲۰۲۵ چقدر بود و امروز (۲۰۲۶) "
                "چقدر است؟ لطفاً با استناد به هر دو سند سیاست پاسخ بده."
            )
        },
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok", body
    reply = body["reply"]
    assert "SAL-01" in reply, reply
    assert "SAL-02" in reply, reply
    normalized_reply = _digit_text(reply)
    tokens = set(re.findall(r"\d+", normalized_reply))
    assert "15" in tokens, reply
    assert "10" in tokens, reply

    tool_names = [step["tool_name"] for step in body["tool_calls"]]
    assert "search_knowledge" in tool_names
    retrieved_ids = {doc["doc_id"] for doc in body["retrieved_docs"]}
    assert {"SAL-01", "SAL-02"} <= retrieved_ids
