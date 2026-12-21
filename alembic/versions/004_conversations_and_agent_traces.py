"""conversations, messages, and agent traces for Phase 4 chat agent

Revision ID: 004_conversations_and_agent_traces
Revises: 003_knowledge_rag_pgvector
Create Date: 2026-12-21

"""

from collections.abc import Sequence

from alembic import op

revision: str = "004_conversations_and_agent_traces"
down_revision: str | None = "003_knowledge_rag_pgvector"
branch_labels: Sequence[str] | str | None = None
depends_on: Sequence[str] | str | None = None

NEW_TABLES = (
    "app.conversations",
    "app.messages",
    "app.agent_traces",
)
NEW_SEQUENCES = (
    "app.messages_id_seq",
    "app.agent_traces_id_seq",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE app.conversations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id integer NOT NULL REFERENCES app.users(id),
            branch text NOT NULL,
            title text NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE app.messages (
            id BIGSERIAL PRIMARY KEY,
            conversation_id uuid NOT NULL REFERENCES app.conversations(id),
            role text NOT NULL CHECK (role IN ('user', 'assistant', 'tool')),
            content text NOT NULL,
            metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE app.agent_traces (
            id BIGSERIAL PRIMARY KEY,
            conversation_id uuid NOT NULL REFERENCES app.conversations(id),
            user_id integer NOT NULL REFERENCES app.users(id),
            branch text NOT NULL,
            user_message text NOT NULL,
            assistant_reply text NOT NULL,
            tool_calls jsonb NOT NULL DEFAULT '[]'::jsonb,
            retrieved_docs jsonb NOT NULL DEFAULT '[]'::jsonb,
            applied_instruction_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
            model_name text NOT NULL,
            prompt_tokens integer NULL,
            completion_tokens integer NULL,
            total_tokens integer NULL,
            latency_ms integer NOT NULL,
            status text NOT NULL CHECK (
                status IN ('ok', 'timeout', 'rate_limited', 'invalid_output', 'error')
            ),
            error_detail text NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute("CREATE INDEX ix_conversations_user_id ON app.conversations (user_id)")
    op.execute(
        "CREATE INDEX ix_messages_conversation_id ON app.messages (conversation_id)"
    )
    op.execute(
        "CREATE INDEX ix_agent_traces_conversation_id "
        "ON app.agent_traces (conversation_id)"
    )
    op.execute(
        "CREATE INDEX ix_agent_traces_user_id ON app.agent_traces (user_id)"
    )

    # erp_app: SELECT/INSERT/UPDATE only (never DELETE) on conversation tables.
    tables = ", ".join(NEW_TABLES)
    sequences = ", ".join(NEW_SEQUENCES)
    op.execute(f"REVOKE ALL ON TABLE {tables} FROM erp_app")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE {tables} TO erp_app")
    op.execute(f"REVOKE ALL ON SEQUENCE {sequences} FROM erp_app")
    op.execute(f"GRANT USAGE, SELECT, UPDATE ON SEQUENCE {sequences} TO erp_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app.agent_traces")
    op.execute("DROP TABLE IF EXISTS app.messages")
    op.execute("DROP TABLE IF EXISTS app.conversations")
