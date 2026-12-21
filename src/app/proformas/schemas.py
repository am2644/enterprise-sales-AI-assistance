from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

PositiveStrictInt = Annotated[StrictInt, Field(gt=0)]
NonNegativeStrictInt = Annotated[StrictInt, Field(ge=0)]
PositiveId = Annotated[StrictInt, Field(ge=1)]

ActionType = Literal["create_proforma", "void_proforma"]
ProformaStatus = Literal["open", "void"]
PendingActionStatus = Literal[
    "pending", "executed", "superseded", "invalidated", "cancelled", "expired"
]


class PrepareCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: PositiveId
    service_id: PositiveId
    qty: PositiveStrictInt | None = None
    users_count: PositiveStrictInt | None = None
    months_count: PositiveStrictInt | None = None
    discount_pct: NonNegativeStrictInt = 0
    supersedes_token: UUID | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("idempotency_key must not be blank")
        return stripped

    @model_validator(mode="after")
    def validate_subscription_helper_pair(self) -> "PrepareCreateRequest":
        if (self.users_count is None) != (self.months_count is None):
            raise ValueError("users_count and months_count must be provided together")
        return self


class PrepareVoidRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    void_reason: str | None = Field(default=None, max_length=1000)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("void_reason")
    @classmethod
    def normalize_void_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("idempotency_key must not be blank")
        return stripped


class CustomerPreview(BaseModel):
    id: int
    name: str
    branch: str
    tier: str


class ServicePreview(BaseModel):
    id: int
    name: str
    unit: str
    price_rial: int


class ProformaOut(BaseModel):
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
    status: ProformaStatus
    idempotency_key: str
    created_by_user_id: int
    created_at: datetime
    voided_by_user_id: int | None
    voided_at: datetime | None
    void_reason: str | None


class PrepareCreateResponse(BaseModel):
    action_type: Literal["create_proforma"] = "create_proforma"
    status: Literal["pending"] = "pending"
    confirmation_token: UUID
    idempotency_key: str
    expires_at: datetime
    branch: str
    customer: CustomerPreview
    service: ServicePreview
    qty: int
    unit_price_rial: int
    discount_pct: int
    gross_amount_rial: int
    final_amount_rial: int
    policy_refs: list[str] = Field(default_factory=lambda: ["OPS-01", "OPS-02", "SAL-02"])


class PrepareVoidResponse(BaseModel):
    action_type: Literal["void_proforma"] = "void_proforma"
    status: Literal["pending"] = "pending"
    confirmation_token: UUID
    idempotency_key: str
    expires_at: datetime
    branch: str
    proforma: ProformaOut
    void_reason: str | None = None
    policy_refs: list[str] = Field(default_factory=lambda: ["OPS-01", "OPS-02"])


class ConfirmResponse(BaseModel):
    action_type: ActionType
    confirmation_token: UUID
    idempotency_key: str
    already_executed: bool
    proforma: ProformaOut
    policy_refs: list[str]


class ActionStatusResponse(BaseModel):
    action_type: ActionType
    confirmation_token: UUID
    idempotency_key: str
    status: PendingActionStatus
    branch: str
    proforma_id: int | None
    invalidation_reason: str | None
    created_at: datetime
    expires_at: datetime
    executed_at: datetime | None


class ProformaListMetadata(BaseModel):
    branch: str
    currency: Literal["IRR"] = "IRR"
    policy_refs: list[str] = Field(default_factory=lambda: ["OPS-01"])


class ProformaListResponse(BaseModel):
    items: list[ProformaOut]
    count: int
    metadata: ProformaListMetadata
