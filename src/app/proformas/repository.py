import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class CustomerRecord:
    id: int
    name: str
    branch: str
    tier: str


@dataclass(frozen=True)
class ServiceRecord:
    id: int
    name: str
    unit: str
    price_rial: int
    active: bool


@dataclass(frozen=True)
class PendingActionRow:
    id: int
    confirmation_token: UUID
    idempotency_key: str
    action_type: str
    user_id: int
    branch: str
    payload: dict[str, Any]
    payload_hash: str
    status: str
    invalidation_reason: str | None
    result_proforma_id: int | None
    created_at: datetime
    expires_at: datetime
    executed_at: datetime | None


@dataclass(frozen=True)
class ProformaRow:
    id: int
    customer_id: int
    customer_name: str
    branch: str
    service_id: int
    service_name: str
    qty: int
    unit_price_rial: int
    discount_pct: int
    gross_amount_rial: int
    final_amount_rial: int
    status: str
    idempotency_key: str
    created_by_user_id: int
    created_at: datetime
    voided_by_user_id: int | None
    voided_at: datetime | None
    void_reason: str | None


def _pending_from_row(row: Any) -> PendingActionRow:
    return PendingActionRow(
        id=int(row["id"]),
        confirmation_token=row["confirmation_token"],
        idempotency_key=row["idempotency_key"],
        action_type=row["action_type"],
        user_id=int(row["user_id"]),
        branch=row["branch"],
        payload=row["payload"],
        payload_hash=row["payload_hash"],
        status=row["status"],
        invalidation_reason=row["invalidation_reason"],
        result_proforma_id=(
            int(row["result_proforma_id"]) if row["result_proforma_id"] is not None else None
        ),
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        executed_at=row["executed_at"],
    )


def _proforma_from_row(row: Any) -> ProformaRow:
    return ProformaRow(
        id=int(row["id"]),
        customer_id=int(row["customer_id"]),
        customer_name=row["customer_name"],
        branch=row["branch"],
        service_id=int(row["service_id"]),
        service_name=row["service_name"],
        qty=int(row["qty"]),
        unit_price_rial=int(row["unit_price_rial"]),
        discount_pct=int(row["discount_pct"]),
        gross_amount_rial=int(row["gross_amount_rial"]),
        final_amount_rial=int(row["final_amount_rial"]),
        status=row["status"],
        idempotency_key=row["idempotency_key"],
        created_by_user_id=int(row["created_by_user_id"]),
        created_at=row["created_at"],
        voided_by_user_id=(
            int(row["voided_by_user_id"]) if row["voided_by_user_id"] is not None else None
        ),
        voided_at=row["voided_at"],
        void_reason=row["void_reason"],
    )


_PROFORMA_SELECT = """
    SELECT p.id,
           p.customer_id,
           c.name AS customer_name,
           p.branch,
           p.service_id,
           s.name AS service_name,
           p.qty,
           p.unit_price_rial,
           p.discount_pct,
           p.gross_amount_rial,
           p.final_amount_rial,
           p.status,
           p.idempotency_key,
           p.created_by_user_id,
           p.created_at,
           p.voided_by_user_id,
           p.voided_at,
           p.void_reason
    FROM app.proformas p
    JOIN source.customers c ON c.id = p.customer_id
    JOIN source.services s ON s.id = p.service_id
"""


class ProformasRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_customer(self, customer_id: int) -> CustomerRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT id, name, branch, tier
                    FROM source.customers
                    WHERE id = :customer_id
                    """
                ),
                {"customer_id": customer_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        return CustomerRecord(
            id=int(row["id"]),
            name=row["name"],
            branch=row["branch"],
            tier=row["tier"],
        )

    def get_service(self, service_id: int) -> ServiceRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT id, name, unit, price_rial, active
                    FROM source.services
                    WHERE id = :service_id
                    """
                ),
                {"service_id": service_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        return ServiceRecord(
            id=int(row["id"]),
            name=row["name"],
            unit=row["unit"],
            price_rial=int(row["price_rial"]),
            active=bool(row["active"]),
        )

    def get_pending_action_by_idempotency_key(
        self, idempotency_key: str
    ) -> PendingActionRow | None:
        row = (
            self._session.execute(
                text(
                    "SELECT * FROM app.pending_actions WHERE idempotency_key = :idempotency_key"
                ),
                {"idempotency_key": idempotency_key},
            )
            .mappings()
            .first()
        )
        return _pending_from_row(row) if row is not None else None

    def get_pending_action_by_token(self, token: str) -> PendingActionRow | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT * FROM app.pending_actions
                    WHERE confirmation_token = CAST(:token AS uuid)
                    """
                ),
                {"token": token},
            )
            .mappings()
            .first()
        )
        return _pending_from_row(row) if row is not None else None

    def lock_pending_action_by_token(self, token: str) -> PendingActionRow | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT * FROM app.pending_actions
                    WHERE confirmation_token = CAST(:token AS uuid)
                    FOR UPDATE
                    """
                ),
                {"token": token},
            )
            .mappings()
            .first()
        )
        return _pending_from_row(row) if row is not None else None

    def create_pending_action(
        self,
        *,
        confirmation_token: str,
        idempotency_key: str,
        action_type: str,
        user_id: int,
        branch: str,
        payload: dict[str, Any],
        payload_hash: str,
        status: str,
        expires_at: datetime,
    ) -> PendingActionRow:
        row = (
            self._session.execute(
                text(
                    """
                    INSERT INTO app.pending_actions (
                        confirmation_token,
                        idempotency_key,
                        action_type,
                        user_id,
                        branch,
                        payload,
                        payload_hash,
                        status,
                        expires_at
                    )
                    VALUES (
                        CAST(:confirmation_token AS uuid),
                        :idempotency_key,
                        :action_type,
                        :user_id,
                        :branch,
                        CAST(:payload AS jsonb),
                        :payload_hash,
                        :status,
                        :expires_at
                    )
                    RETURNING *
                    """
                ),
                {
                    "confirmation_token": confirmation_token,
                    "idempotency_key": idempotency_key,
                    "action_type": action_type,
                    "user_id": user_id,
                    "branch": branch,
                    "payload": json.dumps(payload, ensure_ascii=False),
                    "payload_hash": payload_hash,
                    "status": status,
                    "expires_at": expires_at,
                },
            )
            .mappings()
            .one()
        )
        return _pending_from_row(row)

    def mark_pending_superseded(self, pending_id: int) -> None:
        self._session.execute(
            text(
                """
                UPDATE app.pending_actions
                SET status = 'superseded'
                WHERE id = :pending_id
                """
            ),
            {"pending_id": pending_id},
        )

    def mark_pending_invalidated(self, pending_id: int, reason: str) -> None:
        self._session.execute(
            text(
                """
                UPDATE app.pending_actions
                SET status = 'invalidated',
                    invalidation_reason = :reason
                WHERE id = :pending_id
                """
            ),
            {"pending_id": pending_id, "reason": reason},
        )

    def mark_pending_expired(self, pending_id: int, reason: str) -> None:
        self._session.execute(
            text(
                """
                UPDATE app.pending_actions
                SET status = 'expired',
                    invalidation_reason = :reason
                WHERE id = :pending_id
                """
            ),
            {"pending_id": pending_id, "reason": reason},
        )

    def mark_pending_executed(self, pending_id: int, proforma_id: int) -> None:
        self._session.execute(
            text(
                """
                UPDATE app.pending_actions
                SET status = 'executed',
                    result_proforma_id = :proforma_id,
                    executed_at = now()
                WHERE id = :pending_id
                """
            ),
            {"pending_id": pending_id, "proforma_id": proforma_id},
        )

    def insert_proforma(
        self,
        *,
        customer_id: int,
        branch: str,
        service_id: int,
        qty: int,
        unit_price_rial: int,
        discount_pct: int,
        gross_amount_rial: int,
        final_amount_rial: int,
        status: str,
        idempotency_key: str,
        created_by_user_id: int,
    ) -> int:
        proforma_id = self._session.execute(
            text(
                """
                INSERT INTO app.proformas (
                    customer_id,
                    branch,
                    service_id,
                    qty,
                    unit_price_rial,
                    discount_pct,
                    gross_amount_rial,
                    final_amount_rial,
                    status,
                    idempotency_key,
                    created_by_user_id
                )
                VALUES (
                    :customer_id,
                    :branch,
                    :service_id,
                    :qty,
                    :unit_price_rial,
                    :discount_pct,
                    :gross_amount_rial,
                    :final_amount_rial,
                    :status,
                    :idempotency_key,
                    :created_by_user_id
                )
                RETURNING id
                """
            ),
            {
                "customer_id": customer_id,
                "branch": branch,
                "service_id": service_id,
                "qty": qty,
                "unit_price_rial": unit_price_rial,
                "discount_pct": discount_pct,
                "gross_amount_rial": gross_amount_rial,
                "final_amount_rial": final_amount_rial,
                "status": status,
                "idempotency_key": idempotency_key,
                "created_by_user_id": created_by_user_id,
            },
        ).scalar_one()
        return int(proforma_id)

    def insert_audit_log(
        self,
        *,
        proforma_id: int,
        action: str,
        actor_user_id: int,
        idempotency_key: str,
        details: dict[str, Any],
    ) -> None:
        self._session.execute(
            text(
                """
                INSERT INTO app.proforma_audit_log (
                    proforma_id,
                    action,
                    actor_user_id,
                    idempotency_key,
                    details
                )
                VALUES (
                    :proforma_id,
                    :action,
                    :actor_user_id,
                    :idempotency_key,
                    CAST(:details AS jsonb)
                )
                """
            ),
            {
                "proforma_id": proforma_id,
                "action": action,
                "actor_user_id": actor_user_id,
                "idempotency_key": idempotency_key,
                "details": json.dumps(details, ensure_ascii=False),
            },
        )

    def get_proforma(self, proforma_id: int) -> ProformaRow | None:
        row = (
            self._session.execute(
                text(f"{_PROFORMA_SELECT} WHERE p.id = :proforma_id"),
                {"proforma_id": proforma_id},
            )
            .mappings()
            .first()
        )
        return _proforma_from_row(row) if row is not None else None

    def lock_proforma(self, proforma_id: int) -> ProformaRow | None:
        row = (
            self._session.execute(
                text(f"{_PROFORMA_SELECT} WHERE p.id = :proforma_id FOR UPDATE OF p"),
                {"proforma_id": proforma_id},
            )
            .mappings()
            .first()
        )
        return _proforma_from_row(row) if row is not None else None

    def update_proforma_void(
        self, *, proforma_id: int, user_id: int, void_reason: str | None
    ) -> None:
        self._session.execute(
            text(
                """
                UPDATE app.proformas
                SET status = 'void',
                    voided_by_user_id = :user_id,
                    voided_at = now(),
                    void_reason = :void_reason
                WHERE id = :proforma_id
                """
            ),
            {
                "proforma_id": proforma_id,
                "user_id": user_id,
                "void_reason": void_reason,
            },
        )

    def list_proformas(
        self, *, branch: str, status_filter: str | None = None
    ) -> list[ProformaRow]:
        params: dict[str, Any] = {"branch": branch}
        status_clause = ""
        if status_filter is not None:
            status_clause = " AND p.status = :status_filter"
            params["status_filter"] = status_filter
        sql = text(
            f"{_PROFORMA_SELECT} WHERE p.branch = :branch{status_clause} "
            "ORDER BY p.id DESC"
        )
        rows = self._session.execute(sql, params).mappings().all()
        return [_proforma_from_row(row) for row in rows]
