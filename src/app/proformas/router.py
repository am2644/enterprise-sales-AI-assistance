from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserContext
from app.core.db import get_db
from app.proformas.schemas import (
    ActionStatusResponse,
    ConfirmResponse,
    PrepareCreateRequest,
    PrepareCreateResponse,
    PrepareVoidRequest,
    PrepareVoidResponse,
    ProformaListResponse,
    ProformaOut,
)
from app.proformas.service import ProformasService

router = APIRouter(prefix="/proformas", tags=["proformas"])


def get_proformas_service(
    session: Annotated[Session, Depends(get_db)],
) -> ProformasService:
    return ProformasService(session)


ServiceDep = Annotated[ProformasService, Depends(get_proformas_service)]
CurrentUserDep = Annotated[UserContext, Depends(get_current_user)]


@router.post("/drafts", response_model=PrepareCreateResponse)
def prepare_create(
    payload: PrepareCreateRequest,
    user: CurrentUserDep,
    service: ServiceDep,
) -> PrepareCreateResponse:
    return service.prepare_create(user, payload)


@router.post("/{proforma_id}/void-draft", response_model=PrepareVoidResponse)
def prepare_void(
    proforma_id: int,
    user: CurrentUserDep,
    service: ServiceDep,
    payload: PrepareVoidRequest | None = None,
) -> PrepareVoidResponse:
    return service.prepare_void(user, proforma_id, payload or PrepareVoidRequest())


@router.post("/actions/{confirmation_token}/confirm", response_model=ConfirmResponse)
def confirm_action(
    confirmation_token: UUID,
    user: CurrentUserDep,
    service: ServiceDep,
) -> ConfirmResponse:
    return service.confirm(user, confirmation_token)


@router.get(
    "/actions/{token_or_idempotency_key}/status", response_model=ActionStatusResponse
)
def action_status(
    token_or_idempotency_key: str,
    user: CurrentUserDep,
    service: ServiceDep,
) -> ActionStatusResponse:
    return service.get_action_status(user, token_or_idempotency_key)


@router.get("", response_model=ProformaListResponse)
def list_proformas(
    user: CurrentUserDep,
    service: ServiceDep,
    status: Annotated[Literal["open", "void"] | None, Query()] = None,
) -> ProformaListResponse:
    return service.list_proformas(user, status_filter=status)


@router.get("/{proforma_id}", response_model=ProformaOut)
def get_proforma(
    proforma_id: int,
    user: CurrentUserDep,
    service: ServiceDep,
) -> ProformaOut:
    return service.get_proforma(user, proforma_id)
