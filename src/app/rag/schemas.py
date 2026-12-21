"""Pydantic schemas for the temporal hybrid knowledge retrieval API."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

TemporalMode = Literal["point_in_time", "all_versions", "none"]
RetrievalStrategy = Literal["vector_only", "bm25_only", "hybrid", "hybrid_rerank"]


class KnowledgeSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    top_k: StrictInt = Field(default=3, ge=1, le=20)
    as_of_date: date | None = None
    temporal_mode: TemporalMode = "point_in_time"
    strategy: RetrievalStrategy = "hybrid_rerank"

    @field_validator("query")
    @classmethod
    def strip_query(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("query must not be blank")
        return stripped


class KnowledgeDocumentOut(BaseModel):
    doc_id: str
    title: str
    effective_from: date
    effective_to: date | None
    is_archived: bool
    updated_at: datetime


class KnowledgeDocumentListResponse(BaseModel):
    items: list[KnowledgeDocumentOut]
    count: int


class KnowledgeHit(BaseModel):
    doc_id: str
    title: str
    content: str
    effective_from: date
    effective_to: date | None
    is_archived: bool
    is_valid_at_base_date: bool
    score: float
    vector_score: float | None = None
    bm25_score: float | None = None
    rerank_score: float | None = None
    strategy_used: RetrievalStrategy
    fallback_used: bool
    has_sufficient_evidence: bool
    insufficiency_reason: str | None = None


class KnowledgeSearchResponse(BaseModel):
    query: str
    as_of_date: date
    temporal_mode: TemporalMode
    requested_strategy: RetrievalStrategy
    strategy_used: RetrievalStrategy
    fallback_used: bool
    warning: str | None = None
    has_sufficient_evidence: bool
    insufficiency_reason: str | None = None
    results: list[KnowledgeHit]
