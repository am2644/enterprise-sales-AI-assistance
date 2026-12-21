"""Unit tests for RAG clients, retries, and graceful rerank fallback."""

from __future__ import annotations

import json
from datetime import date, datetime

import httpx
import pytest

from app.rag.clients import (
    CohereCompatibleRerankClient,
    EmbeddingClientError,
    OpenAICompatibleEmbeddingClient,
    RerankClientError,
    RerankResult,
)
from app.rag.repository import KnowledgeChunkRow
from app.rag.retriever import KnowledgeRetriever
from app.rag.schemas import KnowledgeSearchRequest


def _embedding_client(
    handler,
    *,
    dimensions: int = 3,
    max_retries: int = 2,
    sleeps: list[float] | None = None,
    timeout: float = 1.0,
) -> OpenAICompatibleEmbeddingClient:
    recorded_sleeps = sleeps if sleeps is not None else []
    return OpenAICompatibleEmbeddingClient(
        api_key="test-key",
        base_url="https://example.test/v1",
        model="test-embed",
        dimensions=dimensions,
        timeout=timeout,
        max_retries=max_retries,
        backoff_base=0.1,
        transport=httpx.MockTransport(handler),
        sleep=recorded_sleeps.append,
    )


def _rerank_client(
    handler,
    *,
    max_retries: int = 2,
    sleeps: list[float] | None = None,
    timeout: float = 1.0,
) -> CohereCompatibleRerankClient:
    recorded_sleeps = sleeps if sleeps is not None else []
    return CohereCompatibleRerankClient(
        api_key="test-key",
        base_url="https://example.test/v1",
        model="cohere-rerank-v4.0-fast",
        timeout=timeout,
        max_retries=max_retries,
        backoff_base=0.1,
        transport=httpx.MockTransport(handler),
        sleep=recorded_sleeps.append,
    )


def test_embedding_client_posts_payload_and_orders_response_vectors():
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.0, 0.0, 1.0]},
                    {"index": 0, "embedding": [1.0, 0.0, 0.0]},
                ]
            },
        )

    client = _embedding_client(handler)
    vectors = client.embed(["first", "second"])

    assert vectors == [[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
    assert captured["url"] == "https://example.test/v1/embeddings"
    assert captured["auth"] == "Bearer test-key"
    assert captured["payload"] == {
        "model": "test-embed",
        "input": ["first", "second"],
        "dimensions": 3,
    }


def test_embedding_client_validates_vector_dimension():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"data": [{"index": 0, "embedding": [1.0, 2.0]}]}
        )

    client = _embedding_client(handler, dimensions=3)
    with pytest.raises(EmbeddingClientError, match="dimension"):
        client.embed(["text"])


def test_embedding_client_retries_429_and_honors_retry_after():
    attempts = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0.25"})
        return httpx.Response(
            200, json={"data": [{"index": 0, "embedding": [1.0, 0.0, 0.0]}]}
        )

    client = _embedding_client(handler, sleeps=sleeps)
    assert client.embed(["x"]) == [[1.0, 0.0, 0.0]]
    assert attempts["count"] == 2
    assert sleeps == [pytest.approx(0.25)]


def test_embedding_client_retries_5xx_with_bounded_exponential_backoff():
    attempts = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(503)

    client = _embedding_client(handler, max_retries=2, sleeps=sleeps)
    with pytest.raises(EmbeddingClientError, match="HTTP 503"):
        client.embed(["x"])
    assert attempts["count"] == 3
    assert sleeps == [pytest.approx(0.1), pytest.approx(0.2)]


def test_embedding_client_retries_timeouts_and_gives_up():
    attempts = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        raise httpx.ReadTimeout("slow upstream", request=request)

    client = _embedding_client(handler, max_retries=1, sleeps=sleeps, timeout=0.5)
    with pytest.raises(EmbeddingClientError, match="timeout"):
        client.embed(["x"])
    assert attempts["count"] == 2
    assert sleeps == [pytest.approx(0.1)]


def test_embedding_client_does_not_retry_non_retryable_4xx():
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(401, text="unauthorized")

    client = _embedding_client(handler)
    with pytest.raises(EmbeddingClientError, match="HTTP 401"):
        client.embed(["x"])
    assert attempts["count"] == 1


def test_rerank_client_posts_payload_and_parses_results():
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.91},
                    {"index": 0, "relevance_score": 0.12},
                ]
            },
        )

    client = _rerank_client(handler)
    results = client.rerank("query", ["doc a", "doc b"], top_n=2)

    assert results == [
        RerankResult(index=1, relevance_score=0.91),
        RerankResult(index=0, relevance_score=0.12),
    ]
    assert captured["url"] == "https://example.test/v1/rerank"
    assert captured["payload"] == {
        "model": "cohere-rerank-v4.0-fast",
        "query": "query",
        "documents": ["doc a", "doc b"],
        "top_n": 2,
    }


def test_rerank_client_retries_429_then_raises():
    attempts = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(429)

    client = _rerank_client(handler, max_retries=1, sleeps=sleeps)
    with pytest.raises(RerankClientError, match="HTTP 429"):
        client.rerank("query", ["doc"], top_n=1)
    assert attempts["count"] == 2
    assert sleeps == [pytest.approx(0.1)]


def test_rerank_client_times_out_cleanly():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    client = _rerank_client(handler, max_retries=0)
    with pytest.raises(RerankClientError, match="timeout"):
        client.rerank("query", ["doc"], top_n=1)


def _chunk_row(
    doc_id: str,
    title: str,
    content: str,
    *,
    row_id: int,
    effective_from: date = date(2025, 1, 1),
    effective_to: date | None = None,
    is_archived: bool = False,
) -> KnowledgeChunkRow:
    return KnowledgeChunkRow(
        id=row_id,
        doc_id=doc_id,
        chunk_index=0,
        title=title,
        content=content,
        normalized_content=content,
        effective_from=effective_from,
        effective_to=effective_to,
        is_archived=is_archived,
        source_path=f"erp/knowledge/{doc_id}.md",
        content_hash=f"hash-{doc_id}",
        updated_at=datetime(2026, 1, 1),
    )


class _FakeRepository:
    def __init__(self, rows, vector_ranking):
        self._rows = rows
        self._vector_ranking = vector_ranking

    def list_documents(self):
        return []

    def list_chunks(self, temporal_mode="point_in_time", as_of_date=None):
        return list(self._rows)

    def search_vector(
        self,
        *,
        query_embedding,
        temporal_mode="point_in_time",
        as_of_date=None,
        limit=20,
    ):
        return list(self._vector_ranking)[:limit]


class _StaticEmbeddingClient:
    def embed(self, texts):
        return [[1.0, 0.0, 0.0] for _ in texts]


class _RaisingRerankClient:
    def __init__(self, error):
        self._error = error
        self.calls = 0

    def rerank(self, query, documents, top_n=None):
        self.calls += 1
        raise self._error


class _StaticRerankClient:
    def __init__(self, results):
        self._results = results
        self.calls = 0

    def rerank(self, query, documents, top_n=None):
        self.calls += 1
        return list(self._results)


def _fallback_fixtures():
    discount = _chunk_row(
        "SAL-02",
        "تخفیف خدمات",
        "سقف تخفیف برای مشتری طلایی ۱۰ درصد است.",
        row_id=1,
    )
    overdue = _chunk_row(
        "FIN-02",
        "مطالبات معوق",
        "مانده معوق از فاکتور قطعی محاسبه می‌شود.",
        row_id=2,
    )
    repository = _FakeRepository([discount, overdue], [(discount, 0.9), (overdue, 0.4)])
    return discount, overdue, repository


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("simulated timeout"),
        RerankClientError("Rerank request failed with HTTP 429"),
    ],
)
def test_rerank_timeout_or_429_falls_back_to_hybrid_with_flag(error):
    _, _, repository = _fallback_fixtures()
    reranker = _RaisingRerankClient(error)
    retriever = KnowledgeRetriever(
        embedding_client=_StaticEmbeddingClient(),
        rerank_client=reranker,
        repository=repository,
        base_date=date(2026, 12, 31),
    )

    response = retriever.search(
        KnowledgeSearchRequest(query="سقف تخفیف مشتری طلایی", strategy="hybrid_rerank")
    )

    assert reranker.calls == 1
    assert response.requested_strategy == "hybrid_rerank"
    assert response.strategy_used == "hybrid"
    assert response.fallback_used is True
    assert response.warning is not None
    assert "fell back" in response.warning
    assert response.results
    assert response.results[0].doc_id == "SAL-02"
    assert all(hit.fallback_used for hit in response.results)
    assert all(hit.strategy_used == "hybrid" for hit in response.results)
    assert all(hit.rerank_score is None for hit in response.results)
    # RRF: rank 1 in both vector and BM25 rankings => 1/61 + 1/61.
    assert response.results[0].score == pytest.approx(2 / 61)
    assert response.has_sufficient_evidence is True


def test_missing_rerank_client_falls_back_to_hybrid():
    _, _, repository = _fallback_fixtures()
    retriever = KnowledgeRetriever(
        embedding_client=_StaticEmbeddingClient(),
        rerank_client=None,
        repository=repository,
        base_date=date(2026, 12, 31),
    )
    response = retriever.search(
        KnowledgeSearchRequest(query="سقف تخفیف مشتری طلایی", strategy="hybrid_rerank")
    )
    assert response.strategy_used == "hybrid"
    assert response.fallback_used is True
    assert response.warning is not None
    assert "not configured" in response.warning


def test_rerank_success_uses_rerank_scores_and_order():
    _, _, repository = _fallback_fixtures()
    reranker = _StaticRerankClient(
        [
            RerankResult(index=1, relevance_score=0.95),
            RerankResult(index=0, relevance_score=0.1),
        ]
    )
    retriever = KnowledgeRetriever(
        embedding_client=_StaticEmbeddingClient(),
        rerank_client=reranker,
        repository=repository,
        base_date=date(2026, 12, 31),
    )
    response = retriever.search(
        KnowledgeSearchRequest(query="سقف تخفیف مشتری طلایی", strategy="hybrid_rerank")
    )
    assert reranker.calls == 1
    assert response.strategy_used == "hybrid_rerank"
    assert response.fallback_used is False
    assert response.warning is None
    assert [hit.doc_id for hit in response.results] == ["FIN-02", "SAL-02"]
    assert response.results[0].rerank_score == pytest.approx(0.95)
    assert response.results[0].score == pytest.approx(0.95)
    assert response.results[1].rerank_score == pytest.approx(0.1)
    assert response.has_sufficient_evidence is True
