"""Unit tests for RRF fusion, BM25 ranking, and evidence sufficiency."""

from datetime import date, datetime

import pytest

from app.rag.repository import KnowledgeChunkRow
from app.rag.retriever import (
    INSUFFICIENCY_LOW_RELEVANCE,
    INSUFFICIENCY_NO_DOCUMENTS,
    RRF_K,
    RetrievalCandidate,
    assess_evidence_sufficiency,
    rank_chunks_with_bm25,
    reciprocal_rank_fusion,
)


def _chunk(doc_id: str, title: str, content: str, row_id: int = 1) -> KnowledgeChunkRow:
    return KnowledgeChunkRow(
        id=row_id,
        doc_id=doc_id,
        chunk_index=0,
        title=title,
        content=content,
        normalized_content=content,
        effective_from=date(2025, 1, 1),
        effective_to=None,
        is_archived=False,
        source_path=f"erp/knowledge/{doc_id}.md",
        content_hash=f"hash-{doc_id}",
        updated_at=datetime(2026, 1, 1),
    )


def test_rrf_math_with_k_60():
    rankings = [["a", "b", "c"], ["b", "c"]]
    fused = dict(reciprocal_rank_fusion(rankings, k=RRF_K))

    assert RRF_K == 60
    assert fused["a"] == pytest.approx(1 / 61)
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused["c"] == pytest.approx(1 / 63 + 1 / 62)
    assert [key for key, _ in reciprocal_rank_fusion(rankings, k=RRF_K)] == [
        "b",
        "c",
        "a",
    ]


def test_rrf_is_deterministic_and_tie_breaks_by_key():
    rankings = [["b"], ["a"]]
    first = reciprocal_rank_fusion(rankings)
    second = reciprocal_rank_fusion(rankings)
    assert first == second
    assert [key for key, _ in first] == ["a", "b"]
    assert first[0][1] == pytest.approx(first[1][1])


def test_rrf_deduplicates_keys_within_a_single_ranking():
    fused = dict(reciprocal_rank_fusion([["a", "a", "b"]], k=60))
    assert fused["a"] == pytest.approx(1 / 61)
    assert fused["b"] == pytest.approx(1 / 62)


def test_bm25_ranks_relevant_persian_chunk_first_and_skips_unrelated():
    discount = _chunk(
        "SAL-02",
        "تخفیف خدمات",
        "سقف تخفیف برای مشتری طلایی (gold) ۱۰ درصد است.",
        row_id=1,
    )
    overdue = _chunk(
        "FIN-02",
        "مطالبات معوق",
        "اگر تاریخ سررسید فاکتور قطعی پیش از تاریخ گزارش باشد، مانده مثبت معوق است.",
        row_id=2,
    )
    ranked = rank_chunks_with_bm25("سقف تخفیف مشتری طلایی", [overdue, discount])
    assert ranked
    assert ranked[0][0].doc_id == "SAL-02"
    assert ranked[0][1] > 0
    assert rank_chunks_with_bm25("سیاست مرخصی کارمندان", [overdue, discount]) == []


def test_evidence_sufficiency_no_documents():
    sufficient, reason = assess_evidence_sufficiency(
        [], strategy_used="hybrid_rerank", rerank_used=True
    )
    assert sufficient is False
    assert reason == INSUFFICIENCY_NO_DOCUMENTS


def test_evidence_sufficiency_hybrid_lexical_or_vector():
    chunk = _chunk("SAL-02", "تخفیف خدمات", "سقف تخفیف مشتری طلایی")
    lexical = RetrievalCandidate(chunk=chunk, bm25_score=1.5, vector_score=0.1)
    sufficient, reason = assess_evidence_sufficiency(
        [lexical], strategy_used="hybrid", rerank_used=False
    )
    assert sufficient is True
    assert reason is None

    semantic = RetrievalCandidate(chunk=chunk, bm25_score=None, vector_score=0.8)
    sufficient, reason = assess_evidence_sufficiency(
        [semantic], strategy_used="hybrid", rerank_used=False
    )
    assert sufficient is True
    assert reason is None

    unrelated = RetrievalCandidate(chunk=chunk, bm25_score=0.0, vector_score=0.1)
    sufficient, reason = assess_evidence_sufficiency(
        [unrelated], strategy_used="hybrid", rerank_used=False
    )
    assert sufficient is False
    assert reason == INSUFFICIENCY_LOW_RELEVANCE


def test_evidence_sufficiency_strategy_specific_thresholds():
    chunk = _chunk("SAL-02", "تخفیف خدمات", "سقف تخفیف مشتری طلایی")

    bm25_miss = RetrievalCandidate(chunk=chunk, bm25_score=None)
    assert assess_evidence_sufficiency(
        [bm25_miss], strategy_used="bm25_only", rerank_used=False
    ) == (False, INSUFFICIENCY_LOW_RELEVANCE)

    bm25_hit = RetrievalCandidate(chunk=chunk, bm25_score=0.7)
    assert assess_evidence_sufficiency(
        [bm25_hit], strategy_used="bm25_only", rerank_used=False
    ) == (True, None)

    weak_vector = RetrievalCandidate(chunk=chunk, vector_score=0.1)
    assert assess_evidence_sufficiency(
        [weak_vector], strategy_used="vector_only", rerank_used=False
    ) == (False, INSUFFICIENCY_LOW_RELEVANCE)

    strong_vector = RetrievalCandidate(chunk=chunk, vector_score=0.75)
    assert assess_evidence_sufficiency(
        [strong_vector], strategy_used="vector_only", rerank_used=False
    ) == (True, None)

    low_rerank = RetrievalCandidate(chunk=chunk, rerank_score=0.05, bm25_score=1.0)
    assert assess_evidence_sufficiency(
        [low_rerank], strategy_used="hybrid_rerank", rerank_used=True
    ) == (False, INSUFFICIENCY_LOW_RELEVANCE)

    high_rerank = RetrievalCandidate(chunk=chunk, rerank_score=0.85)
    assert assess_evidence_sufficiency(
        [high_rerank], strategy_used="hybrid_rerank", rerank_used=True
    ) == (True, None)
