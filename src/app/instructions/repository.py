from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

_UPDATABLE_COLUMNS = ("title", "content", "priority", "is_active")


@dataclass(frozen=True)
class InstructionRow:
    id: int
    title: str
    content: str
    is_active: bool
    priority: int
    created_at: datetime
    updated_at: datetime


def _instruction_from_row(row: Any) -> InstructionRow:
    return InstructionRow(
        id=int(row["id"]),
        title=row["title"],
        content=row["content"],
        is_active=bool(row["is_active"]),
        priority=int(row["priority"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class InstructionsRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_instructions(self, *, include_inactive: bool) -> list[InstructionRow]:
        where_clause = "" if include_inactive else "WHERE is_active = true"
        sql = text(
            f"""
            SELECT * FROM app.behavioral_instructions
            {where_clause}
            ORDER BY priority ASC, id ASC
            """
        )
        rows = self._session.execute(sql).mappings().all()
        return [_instruction_from_row(row) for row in rows]

    def get_instruction(self, instruction_id: int) -> InstructionRow | None:
        row = (
            self._session.execute(
                text("SELECT * FROM app.behavioral_instructions WHERE id = :id"),
                {"id": instruction_id},
            )
            .mappings()
            .first()
        )
        return _instruction_from_row(row) if row is not None else None

    def create_instruction(
        self, *, title: str, content: str, priority: int, is_active: bool
    ) -> InstructionRow:
        row = (
            self._session.execute(
                text(
                    """
                    INSERT INTO app.behavioral_instructions (
                        title, content, is_active, priority
                    )
                    VALUES (:title, :content, :is_active, :priority)
                    RETURNING *
                    """
                ),
                {
                    "title": title,
                    "content": content,
                    "is_active": is_active,
                    "priority": priority,
                },
            )
            .mappings()
            .one()
        )
        return _instruction_from_row(row)

    def update_instruction(
        self, instruction_id: int, updates: dict[str, Any]
    ) -> InstructionRow | None:
        assignments: list[str] = []
        params: dict[str, Any] = {"instruction_id": instruction_id}
        for column in _UPDATABLE_COLUMNS:
            if column in updates:
                assignments.append(f"{column} = :{column}")
                params[column] = updates[column]
        assignments.append("updated_at = now()")
        sql = text(
            "UPDATE app.behavioral_instructions "
            f"SET {', '.join(assignments)} "
            "WHERE id = :instruction_id "
            "RETURNING *"
        )
        row = self._session.execute(sql, params).mappings().first()
        return _instruction_from_row(row) if row is not None else None
