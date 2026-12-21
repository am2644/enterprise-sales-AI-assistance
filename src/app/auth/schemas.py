from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["sales", "analyst"]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: Role
    branch: str
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class UserContext(BaseModel):
    user_id: int
    username: str
    role: Role
    branch: str
