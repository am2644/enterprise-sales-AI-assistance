"""Raw-SQL repository for app.knowledge_chunks (pgvector + temporal filters).

The runtime role ``erp_app`` only has SELECT/INSERT/UPDATE privileges; all
re-indexing therefore uses ``INSERT ... ON CONFLICT DO UPDATE`` instead of
delete-and-reinsert.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class KnowledgeChunkRow:
    id: int
    doc_id: str
    chunk_index: int
    title: str
    content: str
    normalized_content: str
    effective_from: date
    effective_to: date | None
    is_archived: bool
    source_path: str
    content_hash: str
    updated_at: datetime


@dataclass(frozen=True)
class KnowledgeDocumentRow:
    doc_id: str
    title: str
    effective_from: date
    effective_to: date | None
    is_archived: bool
    updated_at: datetime


def format_vector(vector: Sequence[float]) -> str:
    """Serialize a float vector to the pgvector text literal format."""
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


def _chunk_from_row(row: Any) -> KnowledgeChunkRow:
    return KnowledgeChunkRow(
        id=int(row["id"]),
        doc_id=row["doc_id"],
        chunk_index=int(row["chunk_index"]),
        title=row["title"],
        content=row["content"],
        normalized_content=row["normalized_content"],
        effective_from=row["effective_from"],
        effective_to=row["effective_to"],
        is_archived=bool(row["is_archived"]),
        source_path=row["source_path"],
        content_hash=row["content_hash"],
        updated_at=row["updated_at"],
    )


class KnowledgeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _temporal_filter(
        temporal_mode: str, as_of_date: date | None
    ) -> tuple[str, dict[str, Any]]:
        if temporal_mode == "point_in_time":
            if as_of_date is None:
                raise ValueError("as_of_date is required for point_in_time mode")
            return (
                "effective_from <= :as_of_date "
                "AND (effective_to IS NULL OR effective_to >= :as_of_date)",
                {"as_of_date": as_of_date},
            )
        if temporal_mode in ("all_versions", "none"):
            return "", {}
        raise ValueError(f"Unknown temporal_mode: {temporal_mode}")

    def get_content_hashes(self) -> dict[str, str]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT DISTINCT ON (doc_id) doc_id, content_hash
                    FROM app.knowledge_chunks
                    ORDER BY doc_id ASC, chunk_index ASC
                    """
                )
            )
            .mappings()
            .all()
        )
        return {row["doc_id"]: row["content_hash"] for row in rows}

    def list_documents(self) -> list[KnowledgeDocumentRow]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT DISTINCT ON (doc_id)
                        doc_id, title, effective_from, effective_to,
                        is_archived, updated_at
                    FROM app.knowledge_chunks
                    ORDER BY doc_id ASC, chunk_index ASC
                    """
                )
            )
            .mappings()
            .all()
        )
        return [
            KnowledgeDocumentRow(
                doc_id=row["doc_id"],
                title=row["title"],
                effective_from=row["effective_from"],
                effective_to=row["effective_to"],
                is_archived=bool(row["is_archived"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def upsert_chunk(
        self,
        *,
        doc_id: str,
        chunk_index: int,
        title: str,
        content: str,
        normalized_content: str,
        effective_from: date,
        effective_to: date | None,
        is_archived: bool,
        source_path: str,
        content_hash: str,
        embedding: Sequence[float],
    ) -> int:
        row = (
            self._session.execute(
                text(
                    """
                    INSERT INTO app.knowledge_chunks (
                        doc_id, chunk_index, title, content, normalized_content,
                        effective_from, effective_to, is_archived, source_path,
                        content_hash, embedding, updated_at
                    )
                    VALUES (
                        :doc_id, :chunk_index, :title, :content, :normalized_content,
                        :effective_from, :effective_to, :is_archived, :source_path,
                        :content_hash, CAST(:embedding AS vector), now()
                    )
                    ON CONFLICT (doc_id, chunk_index) DO UPDATE SET
                        title = EXCLUDED.title,
                        content = EXCLUDED.content,
                        normalized_content = EXCLUDED.normalized_content,
                        effective_from = EXCLUDED.effective_from,
                        effective_to = EXCLUDED.effective_to,
                        is_archived = EXCLUDED.is_archived,
                        source_path = EXCLUDED.source_path,
                        content_hash = EXCLUDED.content_hash,
                        embedding = EXCLUDED.embedding,
                        updated_at = now()
                    RETURNING id
                    """
                ),
                {
                    "doc_id": doc_id,
                    "chunk_index": chunk_index,
                    "title": title,
                    "content": content,
                    "normalized_content": normalized_content,
                    "effective_from": effective_from,
                    "effective_to": effective_to,
                    "is_archived": is_archived,
                    "source_path": source_path,
                    "content_hash": content_hash,
                    "embedding": format_vector(embedding),
                },
            )
            .mappings()
            .one()
        )
        return int(row["id"])

    def list_chunks(
        self,
        temporal_mode: str = "point_in_time",
        as_of_date: date | None = None,
    ) -> list[KnowledgeChunkRow]:
        clause, params = self._temporal_filter(temporal_mode, as_of_date)
        where_sql = f"WHERE {clause}" if clause else ""
        rows = (
            self._session.execute(
                text(
                    f"""
                    SELECT id, doc_id, chunk_index, title, content,
                           normalized_content, effective_from, effective_to,
                           is_archived, source_path, content_hash, updated_at
                    FROM app.knowledge_chunks
                    {where_sql}
                    ORDER BY doc_id ASC, chunk_index ASC
                    """
                ),
                params,
            )
            .mappings()
            .all()
        )
        return [_chunk_from_row(row) for row in rows]

    def search_vector(
        self,
        *,
        query_embedding: Sequence[float],
        temporal_mode: str = "point_in_time",
        as_of_date: date | None = None,
        limit: int = 20,
    ) -> list[tuple[KnowledgeChunkRow, float]]:
        clause, params = self._temporal_filter(temporal_mode, as_of_date)
        where_sql = f"WHERE {clause}" if clause else ""
        params["query_embedding"] = format_vector(query_embedding)
        params["limit"] = limit
        rows = (
            self._session.execute(
                text(
                    f"""
                    SELECT id, doc_id, chunk_index, title, content,
                           normalized_content, effective_from, effective_to,
                           is_archived, source_path, content_hash, updated_at,
                           1 - (embedding <=> CAST(:query_embedding AS vector)) AS score
                    FROM app.knowledge_chunks
                    {where_sql}
                    ORDER BY embedding <=> CAST(:query_embedding AS vector) ASC, id ASC
                    LIMIT :limit
                    """
                ),
                params,
            )
            .mappings()
            .all()
        )
        return [(_chunk_from_row(row), float(row["score"])) for row in rows]
