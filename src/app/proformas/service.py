from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.schemas import UserContext
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableError,
)
from app.proformas import calculations
from app.proformas.repository import (
    PendingActionRow,
    ProformaRow,
    ProformasRepository,
    ServiceRecord,
)
from app.proformas.schemas import (
    ActionStatusResponse,
    ConfirmResponse,
    CustomerPreview,
    PrepareCreateRequest,
    PrepareCreateResponse,
    PrepareVoidRequest,
    PrepareVoidResponse,
    ProformaListMetadata,
    ProformaListResponse,
    ProformaOut,
    ServicePreview,
)

PENDING_ACTION_TTL = timedelta(minutes=15)
CREATE_POLICY_REFS = ["OPS-01", "OPS-02", "SAL-02"]
VOID_POLICY_REFS = ["OPS-01", "OPS-02"]

# Test seam: integration tests replace this hook to fail deterministically
# after the proforma INSERT and before commit, verifying full DB rollback.
_after_proforma_insert_hook: Callable[[], None] | None = None


def _proforma_out(row: ProformaRow) -> ProformaOut:
    return ProformaOut(
        id=row.id,
        customer_id=row.customer_id,
        customer_name=row.customer_name,
        branch=row.branch,
        service_id=row.service_id,
        service_name=row.service_name,
        qty=row.qty,
        unit_price_rial=row.unit_price_rial,
        discount_pct=row.discount_pct,
        gross_amount_rial=row.gross_amount_rial,
        final_amount_rial=row.final_amount_rial,
        status=row.status,
        idempotency_key=row.idempotency_key,
        created_by_user_id=row.created_by_user_id,
        created_at=row.created_at,
        voided_by_user_id=row.voided_by_user_id,
        voided_at=row.voided_at,
        void_reason=row.void_reason,
    )


def _validate_discount(discount_pct: int, customer_tier: str) -> int:
    try:
        return calculations.validate_discount_pct(discount_pct, customer_tier)
    except calculations.DiscountCapExceededError as exc:
        raise UnprocessableError(
            str(exc),
            details={
                "code": "discount_cap_exceeded",
                "message": str(exc),
                "requested_discount_pct": exc.requested_discount_pct,
                "max_allowed_discount_pct": exc.max_allowed_discount_pct,
                "suggested_discount_pct": exc.suggested_discount_pct,
                "customer_tier": exc.customer_tier,
            },
        ) from None
    except calculations.InvalidDiscountError as exc:
        raise UnprocessableError(
            str(exc),
            details={"code": "invalid_discount", "message": str(exc)},
        ) from None


class ProformasService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._repo = ProformasRepository(session)

    def _require_sales(self, user: UserContext, action: str) -> None:
        if user.role != "sales":
            raise ForbiddenError(
                f"Access denied: only sales users can {action} proformas"
            )

    def _ensure_idempotency_key_available(self, idempotency_key: str) -> None:
        if self._repo.get_pending_action_by_idempotency_key(idempotency_key) is not None:
            raise ConflictError(
                f"Idempotency key '{idempotency_key}' has already been used"
            )

    def prepare_create(
        self, user: UserContext, payload: PrepareCreateRequest
    ) -> PrepareCreateResponse:
        self._require_sales(user, "prepare")
        customer = self._repo.get_customer(payload.customer_id)
        if customer is None:
            raise NotFoundError(f"Customer {payload.customer_id} not found")
        if customer.branch != user.branch:
            raise ForbiddenError("Access denied: customer belongs to another branch")

        service = self._repo.get_service(payload.service_id)
        if service is None:
            raise NotFoundError(f"Service {payload.service_id} not found")
        if not service.active:
            raise UnprocessableError(
                f"Service '{service.name}' (id={service.id}) is inactive",
                details={
                    "code": "service_inactive",
                    "message": (
                        f"خدمت «{service.name}» (شناسه {service.id}) غیرفعال است و "
                        "امکان صدور پیش‌فاکتور برای آن وجود ندارد."
                    ),
                    "service_id": service.id,
                    "service_name": service.name,
                },
            )

        qty = self._resolve_qty(service, payload)
        _validate_discount(payload.discount_pct, customer.tier)
        amounts = calculations.compute_amounts(
            qty=qty,
            unit_price_rial=service.price_rial,
            discount_pct=payload.discount_pct,
        )

        preview_payload = {
            "branch": customer.branch,
            "customer": {
                "id": customer.id,
                "name": customer.name,
                "branch": customer.branch,
                "tier": customer.tier,
            },
            "service": {
                "id": service.id,
                "name": service.name,
                "unit": service.unit,
            },
            "qty": qty,
            "unit_price_rial": service.price_rial,
            "discount_pct": payload.discount_pct,
            "gross_amount_rial": amounts.gross_amount_rial,
            "final_amount_rial": amounts.final_amount_rial,
        }

        idempotency_key = payload.idempotency_key or str(uuid4())
        self._ensure_idempotency_key_available(idempotency_key)

        superseded: PendingActionRow | None = None
        if payload.supersedes_token is not None:
            superseded = self._repo.lock_pending_action_by_token(
                str(payload.supersedes_token)
            )
            if superseded is None:
                raise NotFoundError("Superseded confirmation token not found")
            if superseded.user_id != user.user_id or superseded.branch != user.branch:
                raise ForbiddenError(
                    "Access denied: pending action belongs to another user or branch"
                )
            if superseded.status != "pending":
                raise ConflictError(
                    "Only a pending confirmation can be superseded "
                    f"(current status: {superseded.status})"
                )

        expires_at = datetime.now(UTC) + PENDING_ACTION_TTL
        payload_hash = calculations.compute_payload_hash(preview_payload)
        try:
            if superseded is not None:
                self._repo.mark_pending_superseded(superseded.id)
            pending = self._repo.create_pending_action(
                confirmation_token=str(uuid4()),
                idempotency_key=idempotency_key,
                action_type="create_proforma",
                user_id=user.user_id,
                branch=customer.branch,
                payload=preview_payload,
                payload_hash=payload_hash,
                status="pending",
                expires_at=expires_at,
            )
            self._session.commit()
        except IntegrityError:
            self._session.rollback()
            raise ConflictError(
                f"Idempotency key '{idempotency_key}' has already been used"
            ) from None

        return PrepareCreateResponse(
            confirmation_token=pending.confirmation_token,
            idempotency_key=pending.idempotency_key,
            expires_at=pending.expires_at,
            branch=pending.branch,
            customer=CustomerPreview(**preview_payload["customer"]),
            service=ServicePreview(
                id=service.id,
                name=service.name,
                unit=service.unit,
                price_rial=service.price_rial,
            ),
            qty=qty,
            unit_price_rial=service.price_rial,
            discount_pct=payload.discount_pct,
            gross_amount_rial=amounts.gross_amount_rial,
            final_amount_rial=amounts.final_amount_rial,
        )

    def _resolve_qty(self, service: ServiceRecord, payload: PrepareCreateRequest) -> int:
        helpers_given = payload.users_count is not None or payload.months_count is not None
        if calculations.is_subscription_unit(service.unit):
            if helpers_given:
                if payload.users_count is None or payload.months_count is None:
                    raise UnprocessableError(
                        "users_count and months_count must both be provided",
                        details={
                            "code": "invalid_quantity",
                            "message": "users_count and months_count must both be provided",
                        },
                    )
                computed = calculations.subscription_quantity(
                    payload.users_count, payload.months_count
                )
                if payload.qty is not None and payload.qty != computed:
                    raise UnprocessableError(
                        "qty must equal users_count * months_count",
                        details={
                            "code": "quantity_mismatch",
                            "message": "qty must equal users_count * months_count",
                            "qty": payload.qty,
                            "computed_qty": computed,
                        },
                    )
                return computed
            if payload.qty is None:
                raise UnprocessableError(
                    "Subscription services require qty or users_count and months_count",
                    details={
                        "code": "missing_quantity",
                        "message": (
                            "Subscription services require qty or "
                            "users_count and months_count"
                        ),
                    },
                )
            return payload.qty

        if helpers_given:
            raise UnprocessableError(
                "users_count and months_count are only supported for subscription services",
                details={
                    "code": "invalid_quantity",
                    "message": (
                        "users_count and months_count are only supported for "
                        "subscription services (کاربر در ماه)"
                    ),
                },
            )
        if payload.qty is None:
            raise UnprocessableError(
                "qty is required",
                details={"code": "missing_quantity", "message": "qty is required"},
            )
        return payload.qty

    def prepare_void(
        self, user: UserContext, proforma_id: int, payload: PrepareVoidRequest
    ) -> PrepareVoidResponse:
        self._require_sales(user, "void")
        proforma = self._repo.get_proforma(proforma_id)
        if proforma is None:
            raise NotFoundError(f"Proforma {proforma_id} not found")
        if proforma.branch != user.branch:
            raise ForbiddenError("Access denied: proforma belongs to another branch")
        if proforma.status != "open":
            raise ConflictError(
                f"Proforma {proforma_id} is not open (status: {proforma.status}); "
                "void history is preserved"
            )

        void_reason = payload.void_reason
        idempotency_key = payload.idempotency_key or str(uuid4())
        self._ensure_idempotency_key_available(idempotency_key)

        void_payload = {
            "branch": proforma.branch,
            "proforma_id": proforma.id,
            "proforma": {
                "id": proforma.id,
                "customer_id": proforma.customer_id,
                "customer_name": proforma.customer_name,
                "service_id": proforma.service_id,
                "service_name": proforma.service_name,
                "qty": proforma.qty,
                "unit_price_rial": proforma.unit_price_rial,
                "discount_pct": proforma.discount_pct,
                "gross_amount_rial": proforma.gross_amount_rial,
                "final_amount_rial": proforma.final_amount_rial,
                "status": proforma.status,
            },
            "void_reason": void_reason,
        }
        expires_at = datetime.now(UTC) + PENDING_ACTION_TTL
        try:
            pending = self._repo.create_pending_action(
                confirmation_token=str(uuid4()),
                idempotency_key=idempotency_key,
                action_type="void_proforma",
                user_id=user.user_id,
                branch=proforma.branch,
                payload=void_payload,
                payload_hash=calculations.compute_payload_hash(void_payload),
                status="pending",
                expires_at=expires_at,
            )
            self._session.commit()
        except IntegrityError:
            self._session.rollback()
            raise ConflictError(
                f"Idempotency key '{idempotency_key}' has already been used"
            ) from None

        return PrepareVoidResponse(
            confirmation_token=pending.confirmation_token,
            idempotency_key=pending.idempotency_key,
            expires_at=pending.expires_at,
            branch=pending.branch,
            proforma=_proforma_out(proforma),
            void_reason=void_reason,
        )

    def confirm(self, user: UserContext, confirmation_token: UUID | str) -> ConfirmResponse:
        self._require_sales(user, "confirm")
        pending = self._repo.lock_pending_action_by_token(str(confirmation_token))
        if pending is None:
            self._session.rollback()
            raise NotFoundError("Confirmation request not found")
        if pending.user_id != user.user_id:
            self._session.rollback()
            raise ForbiddenError(
                "Access denied: this confirmation belongs to another user"
            )
        if pending.branch != user.branch:
            self._session.rollback()
            raise ForbiddenError(
                "Access denied: this confirmation belongs to another branch"
            )

        if pending.status == "executed":
            proforma = (
                self._repo.get_proforma(pending.result_proforma_id)
                if pending.result_proforma_id is not None
                else None
            )
            self._session.commit()
            if proforma is None:
                raise ConflictError("Executed action is missing its proforma record")
            return self._confirm_response(pending, proforma, already_executed=True)

        if pending.status != "pending":
            self._session.rollback()
            reason = pending.invalidation_reason
            message = (
                "Confirmation cannot be executed: "
                f"action is {pending.status}"
            )
            if reason:
                message = f"{message} ({reason})"
            raise ConflictError(message)

        if pending.expires_at <= datetime.now(UTC):
            self._repo.mark_pending_expired(
                pending.id, "Confirmation expired before execution"
            )
            self._session.commit()
            raise ConflictError(
                "Confirmation has expired; prepare a new draft and confirm again"
            )

        if pending.action_type == "create_proforma":
            return self._execute_create(user, pending)
        return self._execute_void(user, pending)

    def _confirm_response(
        self,
        pending: PendingActionRow,
        proforma: ProformaRow,
        *,
        already_executed: bool,
    ) -> ConfirmResponse:
        policy_refs = (
            CREATE_POLICY_REFS
            if pending.action_type == "create_proforma"
            else VOID_POLICY_REFS
        )
        return ConfirmResponse(
            action_type=pending.action_type,
            confirmation_token=pending.confirmation_token,
            idempotency_key=pending.idempotency_key,
            already_executed=already_executed,
            proforma=_proforma_out(proforma),
            policy_refs=list(policy_refs),
        )

    def _execute_create(
        self, user: UserContext, pending: PendingActionRow
    ) -> ConfirmResponse:
        snapshot = pending.payload
        customer_id = int(snapshot["customer"]["id"])
        service_id = int(snapshot["service"]["id"])
        qty = int(snapshot["qty"])
        snapshot_price = int(snapshot["unit_price_rial"])
        discount_pct = int(snapshot["discount_pct"])

        reasons: list[str] = []
        customer = self._repo.get_customer(customer_id)
        service = self._repo.get_service(service_id)
        if customer is None:
            reasons.append("customer no longer exists")
        elif customer.branch != pending.branch:
            reasons.append(
                f"customer branch changed from {pending.branch} to {customer.branch}"
            )
        if service is None:
            reasons.append("service no longer exists")
        else:
            if not service.active:
                reasons.append(f"service '{service.name}' is no longer active")
            if service.price_rial != snapshot_price:
                reasons.append(
                    "service price changed from "
                    f"{snapshot_price} to {service.price_rial} rial"
                )
        if customer is not None:
            try:
                calculations.validate_discount_pct(discount_pct, customer.tier)
            except calculations.DiscountCapExceededError as exc:
                reasons.append(
                    f"discount_pct {discount_pct} exceeds the current "
                    f"{customer.tier} tier cap of {exc.max_allowed_discount_pct}%"
                )
            except calculations.InvalidDiscountError as exc:
                reasons.append(str(exc))

        if reasons or customer is None or service is None:
            reason = "; ".join(reasons) or "required reference data is unavailable"
            self._repo.mark_pending_invalidated(pending.id, reason)
            self._session.commit()
            raise ConflictError(
                "Details changed since this draft was prepared and a fresh "
                f"confirmation is required: {reason}"
            )

        proforma_id = self._repo.insert_proforma(
            customer_id=customer_id,
            branch=customer.branch,
            service_id=service_id,
            qty=qty,
            unit_price_rial=snapshot_price,
            discount_pct=discount_pct,
            gross_amount_rial=int(snapshot["gross_amount_rial"]),
            final_amount_rial=int(snapshot["final_amount_rial"]),
            status="open",
            idempotency_key=pending.idempotency_key,
            created_by_user_id=user.user_id,
        )
        hook = _after_proforma_insert_hook
        if hook is not None:
            hook()

        audit_details = {
            "action": "created",
            "branch": customer.branch,
            "customer": snapshot["customer"],
            "service": snapshot["service"],
            "qty": qty,
            "unit_price_rial": snapshot_price,
            "discount_pct": discount_pct,
            "gross_amount_rial": int(snapshot["gross_amount_rial"]),
            "final_amount_rial": int(snapshot["final_amount_rial"]),
            "payload_hash": pending.payload_hash,
        }
        self._repo.insert_audit_log(
            proforma_id=proforma_id,
            action="created",
            actor_user_id=user.user_id,
            idempotency_key=pending.idempotency_key,
            details=audit_details,
        )
        self._repo.mark_pending_executed(pending.id, proforma_id)
        proforma = self._repo.get_proforma(proforma_id)
        self._session.commit()
        if proforma is None:
            raise ConflictError("Executed action is missing its proforma record")
        return self._confirm_response(pending, proforma, already_executed=False)

    def _execute_void(
        self, user: UserContext, pending: PendingActionRow
    ) -> ConfirmResponse:
        snapshot = pending.payload
        proforma_id = int(snapshot["proforma_id"])
        void_reason = snapshot.get("void_reason")
        proforma = self._repo.lock_proforma(proforma_id)
        if proforma is None:
            reason = f"proforma {proforma_id} no longer exists"
        elif proforma.branch != pending.branch:
            reason = (
                f"proforma {proforma_id} belongs to another branch ({proforma.branch})"
            )
        elif proforma.status != "open":
            reason = (
                f"proforma {proforma_id} is no longer open (status: {proforma.status})"
            )
        else:
            reason = None

        if reason is not None:
            self._repo.mark_pending_invalidated(pending.id, reason)
            self._session.commit()
            raise ConflictError(
                "Proforma changed since this void draft was prepared and a fresh "
                f"confirmation is required: {reason}"
            )

        self._repo.update_proforma_void(
            proforma_id=proforma_id,
            user_id=user.user_id,
            void_reason=void_reason,
        )
        audit_details = {
            "action": "voided",
            "proforma_id": proforma_id,
            "previous_status": "open",
            "void_reason": void_reason,
            "customer_id": int(snapshot["proforma"]["customer_id"]),
            "service_id": int(snapshot["proforma"]["service_id"]),
            "qty": int(snapshot["proforma"]["qty"]),
            "final_amount_rial": int(snapshot["proforma"]["final_amount_rial"]),
            "payload_hash": pending.payload_hash,
        }
        self._repo.insert_audit_log(
            proforma_id=proforma_id,
            action="voided",
            actor_user_id=user.user_id,
            idempotency_key=pending.idempotency_key,
            details=audit_details,
        )
        self._repo.mark_pending_executed(pending.id, proforma_id)
        updated = self._repo.get_proforma(proforma_id)
        self._session.commit()
        if updated is None:
            raise ConflictError("Executed action is missing its proforma record")
        return self._confirm_response(pending, updated, already_executed=False)

    def get_action_status(
        self, user: UserContext, token_or_idempotency_key: str
    ) -> ActionStatusResponse:
        pending: PendingActionRow | None = None
        try:
            UUID(token_or_idempotency_key)
            looks_like_uuid = True
        except ValueError:
            looks_like_uuid = False
        if looks_like_uuid:
            pending = self._repo.get_pending_action_by_token(token_or_idempotency_key)
        if pending is None:
            pending = self._repo.get_pending_action_by_idempotency_key(
                token_or_idempotency_key
            )
        if pending is None:
            raise NotFoundError("Confirmation action not found")
        if pending.branch != user.branch:
            raise ForbiddenError(
                "Access denied: confirmation action belongs to another branch"
            )
        return ActionStatusResponse(
            action_type=pending.action_type,
            confirmation_token=pending.confirmation_token,
            idempotency_key=pending.idempotency_key,
            status=pending.status,
            branch=pending.branch,
            proforma_id=pending.result_proforma_id,
            invalidation_reason=pending.invalidation_reason,
            created_at=pending.created_at,
            expires_at=pending.expires_at,
            executed_at=pending.executed_at,
        )

    def list_proformas(
        self, user: UserContext, status_filter: str | None = None
    ) -> ProformaListResponse:
        rows = self._repo.list_proformas(
            branch=user.branch, status_filter=status_filter
        )
        items = [_proforma_out(row) for row in rows]
        return ProformaListResponse(
            items=items,
            count=len(items),
            metadata=ProformaListMetadata(branch=user.branch),
        )

    def get_proforma(self, user: UserContext, proforma_id: int) -> ProformaOut:
        proforma = self._repo.get_proforma(proforma_id)
        if proforma is None:
            raise NotFoundError(f"Proforma {proforma_id} not found")
        if proforma.branch != user.branch:
            raise ForbiddenError("Access denied: proforma belongs to another branch")
        return _proforma_out(proforma)
