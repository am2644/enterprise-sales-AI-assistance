"""Schemas for dynamic behavioral instructions.

Behavioral instructions are strictly presentation/style preferences for the
assistant. They can never override RBAC rules or the OPS-02 explicit
confirmation requirements; those policies are enforced in code, not here.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator


def _strip_non_blank(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("must not be blank")
    return stripped


class InstructionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4000)
    priority: StrictInt = 100
    is_active: StrictBool = True

    @field_validator("title", "content")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip_non_blank(value)


class InstructionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=4000)
    priority: StrictInt | None = None
    is_active: StrictBool | None = None

    @field_validator("title", "content")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_non_blank(value)


class InstructionOut(BaseModel):
    id: int
    title: str
    content: str
    is_active: bool
    priority: int
    created_at: datetime
    updated_at: datetime


class InstructionListResponse(BaseModel):
    items: list[InstructionOut]
    count: int
