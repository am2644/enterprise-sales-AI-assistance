from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserContext
from app.core.db import get_db
from app.instructions.schemas import (
    InstructionCreate,
    InstructionListResponse,
    InstructionOut,
    InstructionUpdate,
)
from app.instructions.service import InstructionsService

router = APIRouter(prefix="/instructions", tags=["instructions"])


def get_instructions_service(
    session: Annotated[Session, Depends(get_db)],
) -> InstructionsService:
    return InstructionsService(session)


ServiceDep = Annotated[InstructionsService, Depends(get_instructions_service)]
CurrentUserDep = Annotated[UserContext, Depends(get_current_user)]


@router.get("", response_model=InstructionListResponse)
def list_instructions(
    user: CurrentUserDep,
    service: ServiceDep,
    include_inactive: Annotated[bool, Query()] = False,
) -> InstructionListResponse:
    return service.list_instructions(include_inactive=include_inactive)


@router.post("", response_model=InstructionOut, status_code=status.HTTP_201_CREATED)
def create_instruction(
    payload: InstructionCreate,
    user: CurrentUserDep,
    service: ServiceDep,
) -> InstructionOut:
    return service.create_instruction(payload)


@router.patch("/{instruction_id}", response_model=InstructionOut)
def update_instruction(
    instruction_id: int,
    payload: InstructionUpdate,
    user: CurrentUserDep,
    service: ServiceDep,
) -> InstructionOut:
    return service.update_instruction(instruction_id, payload)
