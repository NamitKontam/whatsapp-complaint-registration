
import uuid

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)

from app.models.admin import AdminRole

MAX_ADMIN_PASSWORD_LENGTH = 1024


class AdminLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)


class AdminLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class AdminSelfProfileResponse(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        from_attributes=True,
    )

    id: uuid.UUID
    name: str
    email: str
    role: AdminRole
    is_active: bool


class AdminPasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(
        min_length=1,
        max_length=MAX_ADMIN_PASSWORD_LENGTH,
    )
    new_password: str = Field(
        min_length=12,
        max_length=MAX_ADMIN_PASSWORD_LENGTH,
    )

    @field_validator("new_password")
    @classmethod
    def reject_blank_password(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("New password must not be blank")
        return value
