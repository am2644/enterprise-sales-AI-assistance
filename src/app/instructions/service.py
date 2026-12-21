"""Service layer for dynamic behavioral instructions.

Behavioral instructions are strictly presentation/style preferences for the
assistant. They can never override RBAC branch scoping or the OPS-02 two-step
confirmation requirements; those rules are enforced in code and are not
editable through this table.

Active instructions are ordered by priority ascending (lower number first),
then by id ascending, so Phase 4 prompt injection is deterministic.
"""

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, UnprocessableError
from app.instructions.repository import InstructionRow, InstructionsRepository
from app.instructions.schemas import (
    InstructionCreate,
    InstructionListResponse,
    InstructionOut,
    InstructionUpdate,
)


def _instruction_out(row: InstructionRow) -> InstructionOut:
    return InstructionOut(
        id=row.id,
        title=row.title,
        content=row.content,
        is_active=row.is_active,
        priority=row.priority,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class InstructionsService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._repo = InstructionsRepository(session)

    def list_instructions(self, *, include_inactive: bool = False) -> InstructionListResponse:
        rows = self._repo.list_instructions(include_inactive=include_inactive)
        items = [_instruction_out(row) for row in rows]
        return InstructionListResponse(items=items, count=len(items))

    def get_active_instructions(self) -> list[InstructionOut]:
        """Return active behavioral instructions ordered by priority then id.

        Presentation/style preferences only: consumers must never treat these
        as authorization or confirmation policy (RBAC and OPS-02 live in code).
        """
        rows = self._repo.list_instructions(include_inactive=False)
        return [_instruction_out(row) for row in rows]

    def create_instruction(self, payload: InstructionCreate) -> InstructionOut:
        row = self._repo.create_instruction(
            title=payload.title,
            content=payload.content,
            priority=payload.priority,
            is_active=payload.is_active,
        )
        self._session.commit()
        return _instruction_out(row)

    def update_instruction(
        self, instruction_id: int, payload: InstructionUpdate
    ) -> InstructionOut:
        updates = payload.model_dump(exclude_unset=True)
        if any(value is None for value in updates.values()):
            raise UnprocessableError(
                "Provided fields cannot be null",
                details={
                    "code": "invalid_instruction_update",
                    "message": "Provided fields cannot be null",
                },
            )
        if updates:
            row = self._repo.update_instruction(instruction_id, updates)
            if row is None:
                raise NotFoundError(f"Instruction {instruction_id} not found")
            self._session.commit()
            return _instruction_out(row)
        existing = self._repo.get_instruction(instruction_id)
        if existing is None:
            raise NotFoundError(f"Instruction {instruction_id} not found")
        return _instruction_out(existing)


def get_active_instructions(session: Session) -> list[InstructionOut]:
    """Clean entry point for Phase 4 prompt injection (active, priority-ordered)."""
    return InstructionsService(session).get_active_instructions()
