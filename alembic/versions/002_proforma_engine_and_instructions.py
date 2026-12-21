"""proforma engine, pending actions, audit log, and behavioral instructions

Revision ID: 002_proforma_engine_and_instructions
Revises: 001_init_app_schema_and_auth
Create Date: 2026-12-21

"""

from collections.abc import Sequence

from alembic import op

revision: str = "002_proforma_engine_and_instructions"
down_revision: str | None = "001_init_app_schema_and_auth"
branch_labels: Sequence[str] | str | None = None
depends_on: Sequence[str] | str | None = None

NEW_TABLES = (
    "app.proformas",
    "app.pending_actions",
    "app.proforma_audit_log",
    "app.behavioral_instructions",
)
NEW_SEQUENCES = (
    "app.proformas_id_seq",
    "app.pending_actions_id_seq",
    "app.proforma_audit_log_id_seq",
    "app.behavioral_instructions_id_seq",
)


def upgrade() -> None:
    # Alembic's default version_num column is varchar(32); this revision id is longer.
    op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE varchar(128)")
    op.execute(
        """
        CREATE TABLE app.proformas (
            id BIGSERIAL PRIMARY KEY,
            customer_id integer NOT NULL REFERENCES source.customers(id),
            branch text NOT NULL,
            service_id integer NOT NULL REFERENCES source.services(id),
            qty integer NOT NULL CHECK (qty > 0),
            unit_price_rial bigint NOT NULL CHECK (unit_price_rial > 0),
            discount_pct integer NOT NULL CHECK (discount_pct BETWEEN 0 AND 100),
            gross_amount_rial bigint NOT NULL,
            final_amount_rial bigint NOT NULL,
            status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'void')),
            idempotency_key text NOT NULL UNIQUE,
            created_by_user_id integer NOT NULL REFERENCES app.users(id),
            created_at timestamptz NOT NULL DEFAULT now(),
            voided_by_user_id integer NULL REFERENCES app.users(id),
            voided_at timestamptz NULL,
            void_reason text NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE app.pending_actions (
            id BIGSERIAL PRIMARY KEY,
            confirmation_token uuid NOT NULL UNIQUE,
            idempotency_key text NOT NULL UNIQUE,
            action_type text NOT NULL CHECK (
                action_type IN ('create_proforma', 'void_proforma')
            ),
            user_id integer NOT NULL REFERENCES app.users(id),
            branch text NOT NULL,
            payload jsonb NOT NULL,
            payload_hash text NOT NULL,
            status text NOT NULL DEFAULT 'pending' CHECK (
                status IN (
                    'pending', 'executed', 'superseded',
                    'invalidated', 'cancelled', 'expired'
                )
            ),
            invalidation_reason text NULL,
            result_proforma_id bigint NULL REFERENCES app.proformas(id),
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            executed_at timestamptz NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE app.proforma_audit_log (
            id BIGSERIAL PRIMARY KEY,
            proforma_id bigint NOT NULL REFERENCES app.proformas(id),
            action text NOT NULL CHECK (action IN ('created', 'voided')),
            actor_user_id integer NOT NULL REFERENCES app.users(id),
            idempotency_key text NOT NULL,
            details jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE app.behavioral_instructions (
            id BIGSERIAL PRIMARY KEY,
            title text NOT NULL,
            content text NOT NULL,
            is_active boolean NOT NULL DEFAULT true,
            priority integer NOT NULL DEFAULT 100,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute("CREATE INDEX ix_proformas_branch ON app.proformas (branch)")
    op.execute("CREATE INDEX ix_pending_actions_branch ON app.pending_actions (branch)")
    op.execute(
        "CREATE INDEX ix_proforma_audit_log_proforma_id "
        "ON app.proforma_audit_log (proforma_id)"
    )

    tables = ", ".join(NEW_TABLES)
    sequences = ", ".join(NEW_SEQUENCES)
    op.execute(f"REVOKE ALL ON TABLE {tables} FROM erp_app")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE {tables} TO erp_app")
    op.execute(f"REVOKE ALL ON SEQUENCE {sequences} FROM erp_app")
    op.execute(f"GRANT USAGE, SELECT, UPDATE ON SEQUENCE {sequences} TO erp_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app.proforma_audit_log")
    op.execute("DROP TABLE IF EXISTS app.pending_actions")
    op.execute("DROP TABLE IF EXISTS app.proformas")
    op.execute("DROP TABLE IF EXISTS app.behavioral_instructions")
