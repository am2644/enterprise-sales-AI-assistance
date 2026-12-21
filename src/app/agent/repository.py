"""Raw-SQL repository for conversations, messages, and agent traces.

The runtime role ``erp_app`` has SELECT/INSERT/UPDATE privileges only (never
DELETE), so this repository never issues DELETE statements.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ConversationRow:
    id: UUID
    user_id: int
    branch: str
    title: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class MessageRow:
    id: int
    conversation_id: UUID
    role: str
    content: str
    metadata: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True)
class TraceRow:
    id: int
    conversation_id: UUID
    user_id: int
    branch: str
    user_message: str
    assistant_reply: str
    tool_calls: list[dict[str, Any]]
    retrieved_docs: list[dict[str, Any]]
    applied_instruction_ids: list[int]
    model_name: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    latency_ms: int
    status: str
    error_detail: str | None
    created_at: datetime


@dataclass(frozen=True)
class PendingActionContext:
    id: int
    confirmation_token: str
    idempotency_key: str
    action_type: str
    payload: dict[str, Any]
    expires_at: datetime
    created_at: datetime


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _conversation_from_row(row: Any) -> ConversationRow:
    return ConversationRow(
        id=row["id"],
        user_id=int(row["user_id"]),
        branch=row["branch"],
        title=row["title"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _message_from_row(row: Any) -> MessageRow:
    return MessageRow(
        id=int(row["id"]),
        conversation_id=row["conversation_id"],
        role=row["role"],
        content=row["content"],
        metadata=_as_dict(row["metadata"]),
        created_at=row["created_at"],
    )


def _trace_from_row(row: Any) -> TraceRow:
    return TraceRow(
        id=int(row["id"]),
        conversation_id=row["conversation_id"],
        user_id=int(row["user_id"]),
        branch=row["branch"],
        user_message=row["user_message"],
        assistant_reply=row["assistant_reply"],
        tool_calls=_as_list(row["tool_calls"]),
        retrieved_docs=_as_list(row["retrieved_docs"]),
        applied_instruction_ids=[
            int(value) for value in _as_list(row["applied_instruction_ids"])
        ],
        model_name=row["model_name"],
        prompt_tokens=row["prompt_tokens"],
        completion_tokens=row["completion_tokens"],
        total_tokens=row["total_tokens"],
        latency_ms=int(row["latency_ms"]),
        status=row["status"],
        error_detail=row["error_detail"],
        created_at=row["created_at"],
    )


class AgentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def create_conversation(
        self, *, user_id: int, branch: str, title: str | None
    ) -> ConversationRow:
        row = (
            self._session.execute(
                text(
                    """
                    INSERT INTO app.conversations (user_id, branch, title)
                    VALUES (:user_id, :branch, :title)
                    RETURNING *
                    """
                ),
                {"user_id": user_id, "branch": branch, "title": title},
            )
            .mappings()
            .one()
        )
        return _conversation_from_row(row)

    def get_conversation(self, conversation_id: UUID | str) -> ConversationRow | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT * FROM app.conversations
                    WHERE id = CAST(:conversation_id AS uuid)
                    """
                ),
                {"conversation_id": str(conversation_id)},
            )
            .mappings()
            .first()
        )
        return _conversation_from_row(row) if row is not None else None

    def list_conversations(self, user_id: int) -> list[ConversationRow]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT * FROM app.conversations
                    WHERE user_id = :user_id
                    ORDER BY updated_at DESC, created_at DESC
                    """
                ),
                {"user_id": user_id},
            )
            .mappings()
            .all()
        )
        return [_conversation_from_row(row) for row in rows]

    def touch_conversation(self, conversation_id: UUID | str) -> None:
        self._session.execute(
            text(
                """
                UPDATE app.conversations
                SET updated_at = now()
                WHERE id = CAST(:conversation_id AS uuid)
                """
            ),
            {"conversation_id": str(conversation_id)},
        )

    def insert_message(
        self,
        *,
        conversation_id: UUID | str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> MessageRow:
        row = (
            self._session.execute(
                text(
                    """
                    INSERT INTO app.messages (conversation_id, role, content, metadata)
                    VALUES (
                        CAST(:conversation_id AS uuid),
                        :role,
                        :content,
                        CAST(:metadata AS jsonb)
                    )
                    RETURNING *
                    """
                ),
                {
                    "conversation_id": str(conversation_id),
                    "role": role,
                    "content": content,
                    "metadata": _json_dumps(metadata or {}),
                },
            )
            .mappings()
            .one()
        )
        return _message_from_row(row)

    def list_messages(
        self, conversation_id: UUID | str, *, limit: int | None = None
    ) -> list[MessageRow]:
        if limit is None:
            rows = (
                self._session.execute(
                    text(
                        """
                        SELECT * FROM app.messages
                        WHERE conversation_id = CAST(:conversation_id AS uuid)
                        ORDER BY id ASC
                        """
                    ),
                    {"conversation_id": str(conversation_id)},
                )
                .mappings()
                .all()
            )
        else:
            rows = (
                self._session.execute(
                    text(
                        """
                        SELECT * FROM (
                            SELECT * FROM app.messages
                            WHERE conversation_id = CAST(:conversation_id AS uuid)
                            ORDER BY id DESC
                            LIMIT :limit
                        ) recent
                        ORDER BY id ASC
                        """
                    ),
                    {"conversation_id": str(conversation_id), "limit": limit},
                )
                .mappings()
                .all()
            )
        return [_message_from_row(row) for row in rows]

    def insert_trace(
        self,
        *,
        conversation_id: UUID | str,
        user_id: int,
        branch: str,
        user_message: str,
        assistant_reply: str,
        tool_calls: list[dict[str, Any]],
        retrieved_docs: list[dict[str, Any]],
        applied_instruction_ids: list[int],
        model_name: str,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        total_tokens: int | None,
        latency_ms: int,
        status: str,
        error_detail: str | None,
    ) -> TraceRow:
        row = (
            self._session.execute(
                text(
                    """
                    INSERT INTO app.agent_traces (
                        conversation_id, user_id, branch, user_message,
                        assistant_reply, tool_calls, retrieved_docs,
                        applied_instruction_ids, model_name, prompt_tokens,
                        completion_tokens, total_tokens, latency_ms, status,
                        error_detail
                    )
                    VALUES (
                        CAST(:conversation_id AS uuid), :user_id, :branch,
                        :user_message, :assistant_reply,
                        CAST(:tool_calls AS jsonb), CAST(:retrieved_docs AS jsonb),
                        CAST(:applied_instruction_ids AS jsonb), :model_name,
                        :prompt_tokens, :completion_tokens, :total_tokens,
                        :latency_ms, :status, :error_detail
                    )
                    RETURNING *
                    """
                ),
                {
                    "conversation_id": str(conversation_id),
                    "user_id": user_id,
                    "branch": branch,
                    "user_message": user_message,
                    "assistant_reply": assistant_reply,
                    "tool_calls": _json_dumps(tool_calls),
                    "retrieved_docs": _json_dumps(retrieved_docs),
                    "applied_instruction_ids": _json_dumps(applied_instruction_ids),
                    "model_name": model_name,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                    "latency_ms": latency_ms,
                    "status": status,
                    "error_detail": error_detail,
                },
            )
            .mappings()
            .one()
        )
        return _trace_from_row(row)

    def get_trace(self, trace_id: int) -> TraceRow | None:
        row = (
            self._session.execute(
                text("SELECT * FROM app.agent_traces WHERE id = :trace_id"),
                {"trace_id": trace_id},
            )
            .mappings()
            .first()
        )
        return _trace_from_row(row) if row is not None else None

    def list_traces(
        self,
        *,
        user_id: int,
        conversation_id: UUID | str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[TraceRow], int]:
        clauses = ["user_id = :user_id"]
        params: dict[str, Any] = {"user_id": user_id}
        if conversation_id is not None:
            clauses.append("conversation_id = CAST(:conversation_id AS uuid)")
            params["conversation_id"] = str(conversation_id)
        if status is not None:
            clauses.append("status = :status")
            params["status"] = status
        where_sql = " AND ".join(clauses)
        total = int(
            self._session.execute(
                text(f"SELECT count(*) FROM app.agent_traces WHERE {where_sql}"),
                params,
            ).scalar_one()
        )
        rows = (
            self._session.execute(
                text(
                    f"""
                    SELECT * FROM app.agent_traces
                    WHERE {where_sql}
                    ORDER BY id DESC
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {**params, "limit": limit, "offset": offset},
            )
            .mappings()
            .all()
        )
        return [_trace_from_row(row) for row in rows], total

    def list_traces_for_conversation(
        self, conversation_id: UUID | str, user_id: int
    ) -> list[TraceRow]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT * FROM app.agent_traces
                    WHERE conversation_id = CAST(:conversation_id AS uuid)
                      AND user_id = :user_id
                    ORDER BY id ASC
                    """
                ),
                {
                    "conversation_id": str(conversation_id),
                    "user_id": user_id,
                },
            )
            .mappings()
            .all()
        )
        return [_trace_from_row(row) for row in rows]

    def list_active_pending_actions(
        self, *, conversation_id: UUID | str, user_id: int, branch: str
    ) -> list[PendingActionContext]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT pa.id, pa.confirmation_token, pa.idempotency_key,
                           pa.action_type, pa.payload, pa.expires_at, pa.created_at
                    FROM app.pending_actions pa
                    WHERE pa.status = 'pending'
                      AND pa.user_id = :user_id
                      AND pa.branch = :branch
                      AND pa.expires_at > now()
                      AND pa.confirmation_token::text IN (
                          SELECT DISTINCT m.metadata->>'confirmation_token'
                          FROM app.messages m
                          WHERE m.conversation_id = CAST(:conversation_id AS uuid)
                            AND m.role = 'tool'
                            AND m.metadata ? 'confirmation_token'
                      )
                    ORDER BY pa.id DESC
                    """
                ),
                {
                    "conversation_id": str(conversation_id),
                    "user_id": user_id,
                    "branch": branch,
                },
            )
            .mappings()
            .all()
        )
        return [
            PendingActionContext(
                id=int(row["id"]),
                confirmation_token=str(row["confirmation_token"]),
                idempotency_key=row["idempotency_key"],
                action_type=row["action_type"],
                payload=_as_dict(row["payload"]),
                expires_at=row["expires_at"],
                created_at=row["created_at"],
            )
            for row in rows
        ]
