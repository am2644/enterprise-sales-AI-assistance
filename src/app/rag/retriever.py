"""Temporal hybrid retrieval engine: pgvector + BM25 + RRF + optional rerank."""

from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.rag.clients import (
    EmbeddingClient,
    EmbeddingClientError,
    RerankClient,
)
from app.rag.parser import PERSIAN_STOPWORDS, tokenize_persian
from app.rag.repository import KnowledgeChunkRow, KnowledgeRepository
from app.rag.schemas import (
    KnowledgeDocumentListResponse,
    KnowledgeDocumentOut,
    KnowledgeHit,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    RetrievalStrategy,
    TemporalMode,
)

logger = logging.getLogger(__name__)

RRF_K = 60
VECTOR_CANDIDATE_POOL_MULTIPLIER = 5
MIN_CANDIDATE_POOL = 20
RERANK_CANDIDATE_POOL_MULTIPLIER = 4
MIN_RERANK_CANDIDATES = 10
VECTOR_SIMILARITY_THRESHOLD = 0.35
RERANK_RELEVANCE_THRESHOLD = 0.3
BM25_K1 = 1.5
BM25_B = 0.75

INSUFFICIENCY_NO_DOCUMENTS = "no_matching_documents"
INSUFFICIENCY_LOW_RELEVANCE = "low_relevance_scores"


def chunk_key(chunk: KnowledgeChunkRow) -> str:
    return f"{chunk.doc_id}#{chunk.chunk_index}"


def is_valid_on(chunk: KnowledgeChunkRow, day: date) -> bool:
    return chunk.effective_from <= day and (
        chunk.effective_to is None or chunk.effective_to >= day
    )


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[Hashable]], k: int = RRF_K
) -> list[tuple[Hashable, float]]:
    """Fuse ranked lists with Reciprocal Rank Fusion (score += 1 / (k + rank)).

    Ranks are 1-based.  The output is deterministically sorted by score
    descending, then by the string form of the key ascending.
    """
    scores: dict[Hashable, float] = {}
    for ranking in rankings:
        seen: set[Hashable] = set()
        for key in ranking:
            if key in seen:
                continue
            seen.add(key)
            rank = len(seen)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], str(item[0])))


def _lexical_tokens(text_value: str) -> list[str]:
    return [
        token
        for token in tokenize_persian(text_value)
        if token not in PERSIAN_STOPWORDS
    ]


def rank_chunks_with_bm25(
    query: str, chunks: Sequence[KnowledgeChunkRow]
) -> list[tuple[KnowledgeChunkRow, float]]:
    """Rank chunks by BM25 over Persian-normalized title/content/doc_id tokens.

    Uses the non-negative smoothed IDF ``log(1 + (N - df + 0.5) / (df + 0.5))``
    so small candidate sets (e.g. narrow temporal windows) still produce
    positive lexical matches.  High-frequency Persian function words are
    filtered out and chunks with zero lexical overlap are omitted.
    """
    query_tokens = _lexical_tokens(query)
    if not query_tokens or not chunks:
        return []
    corpus = [
        _lexical_tokens(f"{chunk.doc_id} {chunk.title} {chunk.content}")
        for chunk in chunks
    ]
    corpus_size = len(corpus)
    term_frequencies = [Counter(tokens) for tokens in corpus]
    lengths = [len(tokens) for tokens in corpus]
    average_length = sum(lengths) / corpus_size
    if average_length == 0.0:
        return []

    document_frequencies: Counter[str] = Counter()
    for frequencies in term_frequencies:
        document_frequencies.update(frequencies.keys())

    scores = [0.0] * corpus_size
    for token in dict.fromkeys(query_tokens):
        df = document_frequencies.get(token, 0)
        if df == 0:
            continue
        idf = math.log(1.0 + (corpus_size - df + 0.5) / (df + 0.5))
        for index, frequencies in enumerate(term_frequencies):
            tf = frequencies.get(token, 0)
            if tf == 0:
                continue
            length_norm = 1.0 - BM25_B + BM25_B * (lengths[index] / average_length)
            scores[index] += idf * (tf * (BM25_K1 + 1.0)) / (
                tf + BM25_K1 * length_norm
            )

    ranked = [
        (chunk, float(score))
        for chunk, score in zip(chunks, scores, strict=True)
        if score > 0.0
    ]
    ranked.sort(
        key=lambda item: (-item[1], item[0].doc_id, item[0].chunk_index)
    )
    return ranked


@dataclass(frozen=True)
class RetrievalCandidate:
    chunk: KnowledgeChunkRow
    vector_score: float | None = None
    bm25_score: float | None = None
    hybrid_score: float | None = None
    rerank_score: float | None = None


def assess_evidence_sufficiency(
    candidates: Sequence[RetrievalCandidate],
    *,
    strategy_used: RetrievalStrategy,
    rerank_used: bool,
    vector_threshold: float = VECTOR_SIMILARITY_THRESHOLD,
    rerank_threshold: float = RERANK_RELEVANCE_THRESHOLD,
) -> tuple[bool, str | None]:
    if not candidates:
        return False, INSUFFICIENCY_NO_DOCUMENTS

    bm25_scores = [c.bm25_score for c in candidates if c.bm25_score is not None]
    vector_scores = [c.vector_score for c in candidates if c.vector_score is not None]
    rerank_scores = [c.rerank_score for c in candidates if c.rerank_score is not None]
    has_lexical_match = any(score > 0.0 for score in bm25_scores)
    max_vector = max(vector_scores) if vector_scores else None
    max_rerank = max(rerank_scores) if rerank_scores else None

    if strategy_used == "bm25_only":
        sufficient = has_lexical_match
    elif strategy_used == "vector_only":
        sufficient = max_vector is not None and max_vector >= vector_threshold
    elif strategy_used == "hybrid_rerank" and rerank_used and max_rerank is not None:
        sufficient = max_rerank >= rerank_threshold
    else:
        # hybrid, or hybrid_rerank after reranker fallback
        sufficient = has_lexical_match or (
            max_vector is not None and max_vector >= vector_threshold
        )

    if sufficient:
        return True, None
    return False, INSUFFICIENCY_LOW_RELEVANCE


class KnowledgeRetriever:
    def __init__(
        self,
        session: Session | None = None,
        embedding_client: EmbeddingClient | None = None,
        rerank_client: RerankClient | None = None,
        *,
        repository: KnowledgeRepository | None = None,
        base_date: date | None = None,
        vector_similarity_threshold: float = VECTOR_SIMILARITY_THRESHOLD,
        rerank_relevance_threshold: float = RERANK_RELEVANCE_THRESHOLD,
    ) -> None:
        if repository is None:
            if session is None:
                raise ValueError("Either session or repository is required")
            repository = KnowledgeRepository(session)
        self._repository = repository
        self._embedding_client = embedding_client
        self._rerank_client = rerank_client
        self._base_date = base_date or get_settings().base_date
        self._vector_threshold = vector_similarity_threshold
        self._rerank_threshold = rerank_relevance_threshold

    def list_documents(self) -> KnowledgeDocumentListResponse:
        rows = self._repository.list_documents()
        items = [
            KnowledgeDocumentOut(
                doc_id=row.doc_id,
                title=row.title,
                effective_from=row.effective_from,
                effective_to=row.effective_to,
                is_archived=row.is_archived,
                updated_at=row.updated_at,
            )
            for row in rows
        ]
        return KnowledgeDocumentListResponse(items=items, count=len(items))

    def _vector_search(
        self,
        query: str,
        *,
        temporal_mode: TemporalMode,
        as_of_date: date,
        limit: int,
    ) -> list[tuple[KnowledgeChunkRow, float]]:
        if self._embedding_client is None:
            raise EmbeddingClientError("Embedding client is not configured")
        vectors = self._embedding_client.embed([query])
        if len(vectors) != 1:
            raise EmbeddingClientError(
                f"Embedding client returned {len(vectors)} vectors for 1 query"
            )
        return self._repository.search_vector(
            query_embedding=vectors[0],
            temporal_mode=temporal_mode,
            as_of_date=as_of_date,
            limit=limit,
        )

    def _fuse(
        self,
        vector_ranked: Sequence[tuple[KnowledgeChunkRow, float]],
        bm25_ranked: Sequence[tuple[KnowledgeChunkRow, float]],
    ) -> list[RetrievalCandidate]:
        vector_map = {
            chunk_key(chunk): (chunk, score) for chunk, score in vector_ranked
        }
        bm25_map = {chunk_key(chunk): (chunk, score) for chunk, score in bm25_ranked}
        rankings = [
            [chunk_key(chunk) for chunk, _ in vector_ranked],
            [chunk_key(chunk) for chunk, _ in bm25_ranked],
        ]
        fused = reciprocal_rank_fusion(rankings, k=RRF_K)
        candidates: list[RetrievalCandidate] = []
        for key, score in fused:
            chunk = vector_map[key][0] if key in vector_map else bm25_map[key][0]
            candidates.append(
                RetrievalCandidate(
                    chunk=chunk,
                    vector_score=vector_map[key][1] if key in vector_map else None,
                    bm25_score=bm25_map[key][1] if key in bm25_map else None,
                    hybrid_score=score,
                )
            )
        return candidates

    def _rerank_candidates(
        self,
        query: str,
        candidates: Sequence[RetrievalCandidate],
        *,
        top_k: int,
    ) -> tuple[list[RetrievalCandidate], RetrievalStrategy, bool, str | None, bool]:
        hybrid_top = list(candidates[:top_k])
        if not candidates:
            return [], "hybrid_rerank", False, None, False
        if self._rerank_client is None:
            reason = "Rerank client is not configured"
            return (
                hybrid_top,
                "hybrid",
                True,
                f"{reason}; fell back to hybrid RRF ranking.",
                False,
            )

        rerank_pool = candidates[
            : max(top_k * RERANK_CANDIDATE_POOL_MULTIPLIER, MIN_RERANK_CANDIDATES)
        ]
        documents = [candidate.chunk.content for candidate in rerank_pool]
        try:
            results = self._rerank_client.rerank(query, documents, top_n=len(documents))
        except Exception as exc:  # graceful degradation: never crash the search
            logger.warning(
                "Reranker failed (%s: %s); falling back to hybrid RRF ranking",
                type(exc).__name__,
                exc,
            )
            return (
                hybrid_top,
                "hybrid",
                True,
                f"Reranker failed ({type(exc).__name__}); "
                "fell back to hybrid RRF ranking.",
                False,
            )
        if not results:
            logger.warning("Reranker returned no results; falling back to hybrid")
            return (
                hybrid_top,
                "hybrid",
                True,
                "Reranker returned no results; fell back to hybrid RRF ranking.",
                False,
            )

        rerank_scores: dict[int, float] = {}
        for result in results:
            if 0 <= result.index < len(rerank_pool):
                rerank_scores[result.index] = float(result.relevance_score)
        if not rerank_scores:
            return (
                hybrid_top,
                "hybrid",
                True,
                "Reranker returned no valid results; "
                "fell back to hybrid RRF ranking.",
                False,
            )

        reranked = [
            RetrievalCandidate(
                chunk=candidate.chunk,
                vector_score=candidate.vector_score,
                bm25_score=candidate.bm25_score,
                hybrid_score=candidate.hybrid_score,
                rerank_score=rerank_scores[index],
            )
            for index, candidate in enumerate(rerank_pool)
            if index in rerank_scores
        ]
        reranked.sort(
            key=lambda candidate: (
                -(candidate.rerank_score or 0.0),
                -(candidate.hybrid_score or 0.0),
                candidate.chunk.doc_id,
                candidate.chunk.chunk_index,
            )
        )
        return reranked[:top_k], "hybrid_rerank", False, None, True

    @staticmethod
    def _final_score(
        candidate: RetrievalCandidate, strategy_used: RetrievalStrategy
    ) -> float:
        if strategy_used == "vector_only":
            return float(candidate.vector_score or 0.0)
        if strategy_used == "bm25_only":
            return float(candidate.bm25_score or 0.0)
        if strategy_used == "hybrid":
            return float(candidate.hybrid_score or 0.0)
        return float(candidate.rerank_score or 0.0)

    def search(self, request: KnowledgeSearchRequest) -> KnowledgeSearchResponse:
        as_of_date = request.as_of_date or self._base_date
        strategy = request.strategy
        temporal_mode = request.temporal_mode
        pool_size = max(
            request.top_k * VECTOR_CANDIDATE_POOL_MULTIPLIER, MIN_CANDIDATE_POOL
        )

        vector_ranked: list[tuple[KnowledgeChunkRow, float]] = []
        bm25_ranked: list[tuple[KnowledgeChunkRow, float]] = []
        if strategy in ("vector_only", "hybrid", "hybrid_rerank"):
            vector_ranked = self._vector_search(
                request.query,
                temporal_mode=temporal_mode,
                as_of_date=as_of_date,
                limit=pool_size,
            )
        if strategy in ("bm25_only", "hybrid", "hybrid_rerank"):
            chunks = self._repository.list_chunks(
                temporal_mode=temporal_mode, as_of_date=as_of_date
            )
            bm25_ranked = rank_chunks_with_bm25(request.query, chunks)[:pool_size]

        if strategy == "vector_only":
            candidates = [
                RetrievalCandidate(chunk=chunk, vector_score=score)
                for chunk, score in vector_ranked
            ]
            candidates.sort(
                key=lambda c: (
                    -(c.vector_score or 0.0),
                    c.chunk.doc_id,
                    c.chunk.chunk_index,
                )
            )
            ordered = candidates[: request.top_k]
            strategy_used: RetrievalStrategy = "vector_only"
            fallback_used = False
            warning: str | None = None
            rerank_used = False
        elif strategy == "bm25_only":
            ordered = [
                RetrievalCandidate(chunk=chunk, bm25_score=score)
                for chunk, score in bm25_ranked
            ][: request.top_k]
            strategy_used = "bm25_only"
            fallback_used = False
            warning = None
            rerank_used = False
        else:
            fused = self._fuse(vector_ranked, bm25_ranked)
            if strategy == "hybrid":
                ordered = fused[: request.top_k]
                strategy_used = "hybrid"
                fallback_used = False
                warning = None
                rerank_used = False
            else:
                ordered, strategy_used, fallback_used, warning, rerank_used = (
                    self._rerank_candidates(
                        request.query, fused, top_k=request.top_k
                    )
                )

        has_evidence, insufficiency_reason = assess_evidence_sufficiency(
            ordered,
            strategy_used=strategy_used,
            rerank_used=rerank_used,
            vector_threshold=self._vector_threshold,
            rerank_threshold=self._rerank_threshold,
        )

        hits = [
            KnowledgeHit(
                doc_id=candidate.chunk.doc_id,
                title=candidate.chunk.title,
                content=candidate.chunk.content,
                effective_from=candidate.chunk.effective_from,
                effective_to=candidate.chunk.effective_to,
                is_archived=candidate.chunk.is_archived,
                is_valid_at_base_date=is_valid_on(
                    candidate.chunk, self._base_date
                ),
                score=self._final_score(candidate, strategy_used),
                vector_score=candidate.vector_score,
                bm25_score=candidate.bm25_score,
                rerank_score=candidate.rerank_score,
                strategy_used=strategy_used,
                fallback_used=fallback_used,
                has_sufficient_evidence=has_evidence,
                insufficiency_reason=insufficiency_reason,
            )
            for candidate in ordered
        ]

        return KnowledgeSearchResponse(
            query=request.query,
            as_of_date=as_of_date,
            temporal_mode=temporal_mode,
            requested_strategy=strategy,
            strategy_used=strategy_used,
            fallback_used=fallback_used,
            warning=warning,
            has_sufficient_evidence=has_evidence,
            insufficiency_reason=insufficiency_reason,
            results=hits,
        )
