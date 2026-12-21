"""knowledge chunks table for temporal hybrid RAG with pgvector

Revision ID: 003_knowledge_rag_pgvector
Revises: 002_proforma_engine_and_instructions
Create Date: 2026-12-21

"""

from collections.abc import Sequence

from alembic import op

revision: str = "003_knowledge_rag_pgvector"
down_revision: str | None = "002_proforma_engine_and_instructions"
branch_labels: Sequence[str] | str | None = None
depends_on: Sequence[str] | str | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        CREATE TABLE app.knowledge_chunks (
            id BIGSERIAL PRIMARY KEY,
            doc_id text NOT NULL,
            chunk_index integer NOT NULL DEFAULT 0,
            title text NOT NULL,
            content text NOT NULL,
            normalized_content text NOT NULL,
            effective_from date NOT NULL,
            effective_to date NULL,
            is_archived boolean NOT NULL DEFAULT false,
            source_path text NOT NULL,
            content_hash text NOT NULL,
            embedding vector(1536) NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (doc_id, chunk_index)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_knowledge_chunks_doc_id ON app.knowledge_chunks (doc_id)"
    )

    # erp_app: read/insert/update only (never delete) on knowledge chunks.
    op.execute("REVOKE ALL ON TABLE app.knowledge_chunks FROM erp_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON TABLE app.knowledge_chunks TO erp_app"
    )
    op.execute("REVOKE ALL ON SEQUENCE app.knowledge_chunks_id_seq FROM erp_app")
    op.execute(
        "GRANT USAGE, SELECT, UPDATE ON SEQUENCE app.knowledge_chunks_id_seq TO erp_app"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app.knowledge_chunks")
