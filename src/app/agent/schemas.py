"""Pydantic schemas for the Phase 4 chat agent REST API."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

TraceStatus = Literal["ok", "timeout", "rate_limited", "invalid_output", "error"]
MessageRole = Literal["user", "assistant", "tool"]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=8000)
    conversation_id: UUID | None = None

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message must not be blank")
        return stripped


class TokenUsageOut(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class ToolCallTraceOut(BaseModel):
    step: int
    tool_name: str
    arguments: Any = None
    status: str
    duration_ms: int
    result_preview: str | None = None
    error: str | None = None


class RetrievedDocOut(BaseModel):
    doc_id: str
    title: str
    effective_from: date
    effective_to: date | None = None
    score: float
    is_archived: bool


class ChatResponse(BaseModel):
    conversation_id: UUID
    reply: str
    trace_id: int
    status: TraceStatus
    latency_ms: int
    token_usage: TokenUsageOut
    tool_calls: list[ToolCallTraceOut] = Field(default_factory=list)
    retrieved_docs: list[RetrievedDocOut] = Field(default_factory=list)
    applied_instruction_ids: list[int] = Field(default_factory=list)


class ConversationOut(BaseModel):
    id: UUID
    user_id: int
    branch: str
    title: str | None = None
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    items: list[ConversationOut]
    count: int


class MessageOut(BaseModel):
    id: int
    conversation_id: UUID
    role: MessageRole
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class TraceOut(BaseModel):
    id: int
    conversation_id: UUID
    user_id: int
    branch: str
    user_message: str
    assistant_reply: str
    tool_calls: list[ToolCallTraceOut] = Field(default_factory=list)
    retrieved_docs: list[RetrievedDocOut] = Field(default_factory=list)
    applied_instruction_ids: list[int] = Field(default_factory=list)
    model_name: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: int
    status: TraceStatus
    error_detail: str | None = None
    created_at: datetime


class TraceListResponse(BaseModel):
    items: list[TraceOut]
    count: int
    total: int
    limit: int
    offset: int


class ConversationDetailResponse(BaseModel):
    conversation: ConversationOut
    messages: list[MessageOut]
    traces: list[TraceOut]
