"""Idempotent knowledge ingestion CLI.

Usage:
    uv run python -m app.rag.ingest [--force] [--knowledge-dir erp/knowledge]

Unchanged documents (same SHA-256 content hash) are skipped unless ``--force``
is passed.  Upserts use ``ON CONFLICT (doc_id, chunk_index) DO UPDATE`` so the
least-privilege ``erp_app`` role never needs DELETE privileges.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.rag.clients import EmbeddingClient, EmbeddingClientError, build_embedding_client
from app.rag.parser import ParsedChunk, ParsedDocument, load_knowledge_documents
from app.rag.repository import KnowledgeRepository

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class IngestReport:
    knowledge_dir: str
    total_documents: int
    indexed_documents: list[str] = field(default_factory=list)
    skipped_documents: list[str] = field(default_factory=list)
    chunks_upserted: int = 0
    force: bool = False

    @property
    def indexed_count(self) -> int:
        return len(self.indexed_documents)

    @property
    def skipped_count(self) -> int:
        return len(self.skipped_documents)


def _resolve_knowledge_dir(knowledge_dir: str | Path | None) -> Path:
    directory = Path(knowledge_dir) if knowledge_dir else Path(get_settings().knowledge_dir)
    if not directory.is_absolute() and not directory.is_dir():
        candidate = PROJECT_ROOT / directory
        if candidate.is_dir():
            return candidate
    return directory


def ingest_knowledge_base(
    session: Session,
    embedding_client: EmbeddingClient,
    *,
    knowledge_dir: str | Path | None = None,
    force: bool = False,
) -> IngestReport:
    directory = _resolve_knowledge_dir(knowledge_dir)
    documents = load_knowledge_documents(directory)
    repository = KnowledgeRepository(session)
    existing_hashes = repository.get_content_hashes()

    to_index = [
        document
        for document in documents
        if force or existing_hashes.get(document.doc_id) != document.content_hash
    ]
    to_index_ids = {document.doc_id for document in to_index}
    report = IngestReport(
        knowledge_dir=str(directory),
        total_documents=len(documents),
        indexed_documents=[document.doc_id for document in to_index],
        skipped_documents=[
            document.doc_id
            for document in documents
            if document.doc_id not in to_index_ids
        ],
        force=force,
    )
    if not to_index:
        return report

    drafts: list[tuple[ParsedDocument, ParsedChunk]] = [
        (document, chunk) for document in to_index for chunk in document.chunks
    ]
    vectors = embedding_client.embed([chunk.content for _, chunk in drafts])
    if len(vectors) != len(drafts):
        raise EmbeddingClientError(
            f"Embedding client returned {len(vectors)} vectors for {len(drafts)} chunks"
        )

    for (document, chunk), vector in zip(drafts, vectors, strict=True):
        repository.upsert_chunk(
            doc_id=document.doc_id,
            chunk_index=chunk.chunk_index,
            title=document.title,
            content=chunk.content,
            normalized_content=chunk.normalized_content,
            effective_from=document.effective_from,
            effective_to=document.effective_to,
            is_archived=document.is_archived,
            source_path=document.source_path,
            content_hash=document.content_hash,
            embedding=vector,
        )
    session.commit()
    report.chunks_upserted = len(drafts)
    return report


def _report_to_dict(report: IngestReport) -> dict[str, object]:
    return {
        "knowledge_dir": report.knowledge_dir,
        "total_documents": report.total_documents,
        "indexed_count": report.indexed_count,
        "skipped_count": report.skipped_count,
        "chunks_upserted": report.chunks_upserted,
        "indexed_documents": report.indexed_documents,
        "skipped_documents": report.skipped_documents,
        "force": report.force,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ingest ERP knowledge Markdown documents into pgvector"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-index unchanged documents even when content_hash matches",
    )
    parser.add_argument(
        "--knowledge-dir",
        default=None,
        help="Directory containing knowledge .md files (default: KNOWLEDGE_DIR)",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.resolved_openai_api_key and not settings.openai_base_url:
        print(
            "Embedding API key is not configured "
            "(set AVALAI_API_KEY or OPENAI_API_KEY).",
            file=sys.stderr,
        )
        return 1

    embedding_client = build_embedding_client(settings)
    with SessionLocal() as session:
        report = ingest_knowledge_base(
            session,
            embedding_client,
            knowledge_dir=args.knowledge_dir,
            force=args.force,
        )
    print(json.dumps(_report_to_dict(report), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
