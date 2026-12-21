"""Integration tests for temporal hybrid RAG against real PostgreSQL + pgvector.

Deterministic mock embedding/rerank clients keep the suite fast, repeatable, and
offline-safe while exercising the real ingestion, SQL, temporal filters, and
REST endpoints.
"""

from __future__ import annotations

import hashlib
import math

import httpx
import psycopg
import pytest
from sqlalchemy import text

from app.core.db import SessionLocal
from app.main import app
from app.rag.clients import RerankClientError, RerankResult
from app.rag.ingest import ingest_knowledge_base
from app.rag.parser import tokenize_persian
from app.rag.router import get_embedding_client, get_rerank_client

EMBEDDING_DIMENSIONS = 1536
EXPECTED_DOC_IDS = {
    "CRM-01",
    "FIN-01",
    "FIN-02",
    "OPS-01",
    "OPS-02",
    "SAL-01",
    "SAL-02",
}

DISCOUNT_QUERY = "سقف تخفیف خدمات برای مشتری طلایی چقدر است؟"
COMPARISON_QUERY = "مقایسه سقف تخفیف مشتری طلایی در ۲۰۲۵ و ۲۰۲۶"
OUT_OF_SCOPE_QUERY = "سیاست مرخصی کارمندان یا بیمه تکمیلی چیست؟"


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
    def __init__(self) -> None:
        self.calls = 0

    def rerank(self, query, documents, top_n=None):
        self.calls += 1
        query_tokens = set(tokenize_persian(query))
        results = []
        for index, document in enumerate(documents):
            document_tokens = set(tokenize_persian(document))
            score = len(query_tokens & document_tokens) / max(len(query_tokens), 1)
            results.append(RerankResult(index=index, relevance_score=score))
        results.sort(key=lambda result: (-result.relevance_score, result.index))
        return results[: top_n or len(results)]


class FailingRerankClient:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def rerank(self, query, documents, top_n=None):
        raise self._error


@pytest.fixture
def rag_embedding_client() -> DeterministicEmbeddingClient:
    return DeterministicEmbeddingClient()


@pytest.fixture
def rag_rerank_client() -> DeterministicRerankClient:
    return DeterministicRerankClient()


@pytest.fixture
def clean_knowledge_chunks(admin_conn):
    admin_conn.execute("DELETE FROM app.knowledge_chunks")
    yield
    admin_conn.execute("DELETE FROM app.knowledge_chunks")


@pytest.fixture
def override_rag_clients(rag_embedding_client, rag_rerank_client):
    app.dependency_overrides[get_embedding_client] = lambda: rag_embedding_client
    app.dependency_overrides[get_rerank_client] = lambda: rag_rerank_client
    yield
    app.dependency_overrides.pop(get_embedding_client, None)
    app.dependency_overrides.pop(get_rerank_client, None)


@pytest.fixture
def rag_pipeline(clean_knowledge_chunks, rag_embedding_client, override_rag_clients):
    with SessionLocal() as session:
        report = ingest_knowledge_base(session, rag_embedding_client)
    assert report.indexed_count == 7
    return rag_embedding_client


def _search(client, headers: dict[str, str], **payload):
    response = client.post(
        "/api/v1/knowledge/search", json=payload, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_ingest_is_idempotent_as_erp_app_and_preserves_least_privilege(
    clean_knowledge_chunks, rag_embedding_client, admin_conn, app_dsn
):
    with SessionLocal() as session:
        assert session.execute(text("SELECT current_user")).scalar_one() == "erp_app"
        first = ingest_knowledge_base(session, rag_embedding_client)

    assert first.total_documents == 7
    assert first.indexed_count == 7
    assert first.skipped_count == 0
    assert first.chunks_upserted == 7
    assert set(first.indexed_documents) == EXPECTED_DOC_IDS
    assert len(rag_embedding_client.calls) == 1
    assert len(rag_embedding_client.calls[0]) == 7

    rows = admin_conn.execute(
        """
        SELECT id, doc_id, chunk_index, title, effective_from, effective_to,
               is_archived, content, normalized_content, content_hash,
               vector_dims(embedding) AS dims
        FROM app.knowledge_chunks
        ORDER BY doc_id
        """
    ).fetchall()
    assert len(rows) == 7
    assert {row["doc_id"] for row in rows} == EXPECTED_DOC_IDS
    by_id = {row["doc_id"]: row for row in rows}

    sal01 = by_id["SAL-01"]
    assert sal01["title"] == "بایگانی"
    assert sal01["effective_from"].isoformat() == "2025-01-01"
    assert sal01["effective_to"].isoformat() == "2025-12-31"
    assert sal01["is_archived"] is True

    sal02 = by_id["SAL-02"]
    assert sal02["title"] == "تخفیف خدمات"
    assert sal02["effective_from"].isoformat() == "2026-01-01"
    assert sal02["effective_to"] is None
    assert sal02["is_archived"] is False
    assert sal02["chunk_index"] == 0
    assert sal02["content"].startswith("# SAL-02 | تخفیف خدمات |")
    assert "سقف تخفیف برای مشتری طلایی (gold) ۱۰ درصد" in sal02["content"]
    assert "۱۰" not in sal02["normalized_content"]
    assert "10" in sal02["normalized_content"]
    assert len(sal02["content_hash"]) == 64
    assert all(row["dims"] == EMBEDDING_DIMENSIONS for row in rows)
    original_ids = {row["doc_id"]: row["id"] for row in rows}

    # Unchanged documents are skipped without calling the embedding client.
    with SessionLocal() as session:
        second = ingest_knowledge_base(session, rag_embedding_client)
    assert second.indexed_count == 0
    assert second.skipped_count == 7
    assert second.chunks_upserted == 0
    assert len(rag_embedding_client.calls) == 1

    # --force re-embeds and updates rows in place (no duplicates, same ids).
    with SessionLocal() as session:
        forced = ingest_knowledge_base(session, rag_embedding_client, force=True)
    assert forced.indexed_count == 7
    assert forced.chunks_upserted == 7
    assert len(rag_embedding_client.calls) == 2
    after_force = admin_conn.execute(
        "SELECT id, doc_id FROM app.knowledge_chunks ORDER BY doc_id"
    ).fetchall()
    assert len(after_force) == 7
    assert {row["doc_id"]: row["id"] for row in after_force} == original_ids

    privileges = admin_conn.execute(
        """
        SELECT has_table_privilege('erp_app', 'app.knowledge_chunks', 'SELECT') AS sel,
               has_table_privilege('erp_app', 'app.knowledge_chunks', 'INSERT') AS ins,
               has_table_privilege('erp_app', 'app.knowledge_chunks', 'UPDATE') AS upd,
               has_table_privilege('erp_app', 'app.knowledge_chunks', 'DELETE') AS del
        """
    ).fetchone()
    assert privileges == {"sel": True, "ins": True, "upd": True, "del": False}

    with psycopg.connect(app_dsn, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM app.knowledge_chunks")


def test_point_in_time_default_2026_returns_sal02_only(
    client, auth_headers, rag_pipeline
):
    body = _search(client, auth_headers("sales_tehran"), query=DISCOUNT_QUERY)

    assert body["query"] == DISCOUNT_QUERY
    assert body["as_of_date"] == "2026-12-31"
    assert body["temporal_mode"] == "point_in_time"
    assert body["requested_strategy"] == "hybrid_rerank"
    assert body["strategy_used"] == "hybrid_rerank"
    assert body["fallback_used"] is False
    assert body["warning"] is None
    assert body["has_sufficient_evidence"] is True
    assert body["insufficiency_reason"] is None

    results = body["results"]
    assert len(results) == 3
    top = results[0]
    assert top["doc_id"] == "SAL-02"
    assert top["title"] == "تخفیف خدمات"
    assert top["effective_from"] == "2026-01-01"
    assert top["effective_to"] is None
    assert top["is_archived"] is False
    assert top["is_valid_at_base_date"] is True
    assert top["strategy_used"] == "hybrid_rerank"
    assert top["fallback_used"] is False
    assert top["rerank_score"] is not None
    assert top["vector_score"] is not None
    assert top["bm25_score"] is not None
    assert top["score"] == pytest.approx(top["rerank_score"])
    assert top["has_sufficient_evidence"] is True
    assert top["insufficiency_reason"] is None
    assert "سقف تخفیف" in top["content"]

    required_hit_keys = {
        "doc_id",
        "title",
        "content",
        "effective_from",
        "effective_to",
        "is_archived",
        "score",
        "vector_score",
        "bm25_score",
        "rerank_score",
        "strategy_used",
        "fallback_used",
        "has_sufficient_evidence",
        "insufficiency_reason",
    }
    assert required_hit_keys <= set(top)
    assert "SAL-01" not in [hit["doc_id"] for hit in results]


def test_point_in_time_as_of_2025_returns_sal01_only(
    client, auth_headers, rag_pipeline
):
    body = _search(
        client,
        auth_headers("sales_tehran"),
        query=DISCOUNT_QUERY,
        as_of_date="2025-07-01",
    )
    assert body["as_of_date"] == "2025-07-01"
    results = body["results"]
    assert results[0]["doc_id"] == "SAL-01"
    assert results[0]["effective_from"] == "2025-01-01"
    assert results[0]["effective_to"] == "2025-12-31"
    assert results[0]["is_archived"] is True
    assert results[0]["is_valid_at_base_date"] is False
    assert "SAL-02" not in [hit["doc_id"] for hit in results]
    assert body["has_sufficient_evidence"] is True


def test_all_versions_returns_both_sal_versions_with_validity_dates(
    client, auth_headers, rag_pipeline
):
    body = _search(
        client,
        auth_headers("analyst_tehran"),
        query=COMPARISON_QUERY,
        temporal_mode="all_versions",
        top_k=5,
    )
    assert body["temporal_mode"] == "all_versions"
    results = body["results"]
    by_id = {hit["doc_id"]: hit for hit in results}
    assert {"SAL-01", "SAL-02"} <= set(by_id)
    assert {results[0]["doc_id"], results[1]["doc_id"]} == {"SAL-01", "SAL-02"}

    sal01 = by_id["SAL-01"]
    assert sal01["effective_from"] == "2025-01-01"
    assert sal01["effective_to"] == "2025-12-31"
    assert sal01["is_archived"] is True
    assert sal01["is_valid_at_base_date"] is False

    sal02 = by_id["SAL-02"]
    assert sal02["effective_from"] == "2026-01-01"
    assert sal02["effective_to"] is None
    assert sal02["is_archived"] is False
    assert sal02["is_valid_at_base_date"] is True


def test_temporal_mode_none_ablation_includes_archived_and_current(
    client, auth_headers, rag_pipeline
):
    body = _search(
        client,
        auth_headers("sales_tehran"),
        query=DISCOUNT_QUERY,
        temporal_mode="none",
        top_k=5,
    )
    ids = [hit["doc_id"] for hit in body["results"]]
    assert "SAL-01" in ids
    assert "SAL-02" in ids


def test_out_of_scope_query_is_flagged_insufficient(
    client, auth_headers, rag_pipeline
):
    body = _search(client, auth_headers("sales_tehran"), query=OUT_OF_SCOPE_QUERY)
    assert body["has_sufficient_evidence"] is False
    assert body["insufficiency_reason"] is not None
    assert body["results"]
    assert all(hit["has_sufficient_evidence"] is False for hit in body["results"])
    assert all(hit["insufficiency_reason"] is not None for hit in body["results"])


@pytest.mark.parametrize(
    "strategy", ["vector_only", "bm25_only", "hybrid", "hybrid_rerank"]
)
def test_all_retrieval_strategies(strategy, client, auth_headers, rag_pipeline):
    body = _search(
        client,
        auth_headers("sales_isfahan"),
        query="سقف تخفیف مشتری طلایی",
        strategy=strategy,
    )
    assert body["requested_strategy"] == strategy
    assert body["strategy_used"] == strategy
    assert body["fallback_used"] is False
    assert body["has_sufficient_evidence"] is True
    assert body["results"]
    top = body["results"][0]
    assert top["doc_id"] == "SAL-02"
    assert top["strategy_used"] == strategy

    if strategy == "vector_only":
        assert top["vector_score"] is not None
        assert top["bm25_score"] is None
        assert top["rerank_score"] is None
    elif strategy == "bm25_only":
        assert top["vector_score"] is None
        assert top["bm25_score"] is not None
        assert top["rerank_score"] is None
    elif strategy == "hybrid":
        assert top["vector_score"] is not None
        assert top["bm25_score"] is not None
        assert top["rerank_score"] is None
    else:
        assert top["rerank_score"] is not None


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("simulated timeout"),
        RerankClientError("Rerank request failed with HTTP 429"),
    ],
)
def test_rerank_failure_falls_back_to_hybrid_via_api(
    error, client, auth_headers, rag_pipeline
):
    app.dependency_overrides[get_rerank_client] = lambda: FailingRerankClient(error)
    body = _search(client, auth_headers("sales_tehran"), query=DISCOUNT_QUERY)

    assert body["requested_strategy"] == "hybrid_rerank"
    assert body["strategy_used"] == "hybrid"
    assert body["fallback_used"] is True
    assert body["warning"] is not None
    assert body["has_sufficient_evidence"] is True
    assert body["results"][0]["doc_id"] == "SAL-02"
    assert all(hit["strategy_used"] == "hybrid" for hit in body["results"])
    assert all(hit["fallback_used"] is True for hit in body["results"])
    assert all(hit["rerank_score"] is None for hit in body["results"])


def test_documents_endpoint_lists_all_indexed_documents(
    client, auth_headers, rag_pipeline
):
    response = client.get(
        "/api/v1/knowledge/documents", headers=auth_headers("analyst_tehran")
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 7
    ids = [item["doc_id"] for item in body["items"]]
    assert ids == sorted(EXPECTED_DOC_IDS)
    by_id = {item["doc_id"]: item for item in body["items"]}

    sal01 = by_id["SAL-01"]
    assert sal01["title"] == "بایگانی"
    assert sal01["effective_from"] == "2025-01-01"
    assert sal01["effective_to"] == "2025-12-31"
    assert sal01["is_archived"] is True
    assert sal01["updated_at"]

    sal02 = by_id["SAL-02"]
    assert sal02["effective_from"] == "2026-01-01"
    assert sal02["effective_to"] is None
    assert sal02["is_archived"] is False
    assert set(sal02) == {
        "doc_id",
        "title",
        "effective_from",
        "effective_to",
        "is_archived",
        "updated_at",
    }


def test_knowledge_endpoints_require_authentication(client, rag_pipeline):
    assert client.get("/api/v1/knowledge/documents").status_code == 401
    assert (
        client.post("/api/v1/knowledge/search", json={"query": "تخفیف"}).status_code
        == 401
    )


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"query": ""},
        {"query": "   "},
        {"query": "x", "top_k": 0},
        {"query": "x", "top_k": 21},
        {"query": "x", "top_k": "3"},
        {"query": "x", "strategy": "unknown"},
        {"query": "x", "temporal_mode": "future"},
        {"query": "x", "as_of_date": "not-a-date"},
        {"query": "x", "unexpected": 1},
    ],
)
def test_search_request_validation(client, auth_headers, rag_pipeline, payload):
    response = client.post(
        "/api/v1/knowledge/search",
        json=payload,
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 422, (payload, response.text)
