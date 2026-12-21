"""Live AvalAI smoke tests (skipped automatically when no API key is configured).

Run with a configured AVALAI_API_KEY (or OPENAI_API_KEY):
    uv run python -m app.rag.ingest --force
    uv run pytest -m live tests/integration/test_rag_live.py -v
"""

from __future__ import annotations

from datetime import date

import pytest

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.rag.clients import build_embedding_client, build_rerank_client
from app.rag.ingest import ingest_knowledge_base
from app.rag.retriever import KnowledgeRetriever
from app.rag.schemas import KnowledgeSearchRequest

_LIVE_API_KEY = get_settings().resolved_openai_api_key

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not _LIVE_API_KEY,
        reason="AVALAI_API_KEY / OPENAI_API_KEY is not configured",
    ),
]


@pytest.fixture
def live_retriever():
    settings = get_settings()
    embedding_client = build_embedding_client(settings)
    rerank_client = build_rerank_client(settings)
    with SessionLocal() as session:
        report = ingest_knowledge_base(session, embedding_client, force=True)
        assert report.indexed_count == 7
        yield KnowledgeRetriever(session, embedding_client, rerank_client)


def test_live_hybrid_rerank_discount_cap_2025_vs_2026(live_retriever):
    current = live_retriever.search(
        KnowledgeSearchRequest(query="سقف تخفیف مشتری طلایی در ۲۰۲۶ چقدر است؟")
    )
    assert current.strategy_used == "hybrid_rerank"
    assert current.results[0].doc_id == "SAL-02"
    assert "SAL-01" not in {hit.doc_id for hit in current.results}

    historical = live_retriever.search(
        KnowledgeSearchRequest(
            query="سقف تخفیف مشتری طلایی در ۲۰۲۵ چقدر بود؟",
            as_of_date=date(2025, 7, 1),
        )
    )
    assert historical.results[0].doc_id == "SAL-01"
    assert "SAL-02" not in {hit.doc_id for hit in historical.results}

    comparison = live_retriever.search(
        KnowledgeSearchRequest(
            query="مقایسه سقف تخفیف مشتری طلایی در ۲۰۲۵ و ۲۰۲۶",
            temporal_mode="all_versions",
            top_k=5,
        )
    )
    assert {"SAL-01", "SAL-02"} <= {hit.doc_id for hit in comparison.results}


def test_live_hybrid_rerank_active_customer_definition(live_retriever):
    response = live_retriever.search(
        KnowledgeSearchRequest(query="تعریف مشتری فعال (CRM-01) چیست؟")
    )
    assert response.has_sufficient_evidence is True
    assert response.results[0].doc_id == "CRM-01"


def test_live_hybrid_rerank_overdue_receivables(live_retriever):
    response = live_retriever.search(
        KnowledgeSearchRequest(query="مطالبات معوق (FIN-02) چگونه محاسبه می‌شود؟")
    )
    assert response.has_sufficient_evidence is True
    assert response.results[0].doc_id == "FIN-02"


def test_live_hybrid_rerank_out_of_scope_flagged(live_retriever):
    response = live_retriever.search(
        KnowledgeSearchRequest(query="سیاست مرخصی کارمندان یا بیمه تکمیلی چیست؟")
    )
    assert response.has_sufficient_evidence is False
    assert response.insufficiency_reason is not None
