import uuid
from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.core.admin_validation import normalize_admin_email
from app.models.admin import AdminRole
from app.models.admin_activity_log import AdminActivitySource

AdminActivityAction = Literal[
    "ADMIN_CREATED",
    "PROFILE_UPDATED",
    "ROLE_CHANGED",
    "ACTIVATED",
    "DEACTIVATED",
]


class AdminAccountResponse(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        from_attributes=True,
    )

    id: uuid.UUID
    name: str
    email: str
    role: AdminRole
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AdminListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAccountResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class AdminCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    email: EmailStr = Field(max_length=255)
    initial_password: str = Field(min_length=12)
    role: AdminRole = AdminRole.ADMIN

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return normalize_admin_email(value) if isinstance(value, str) else value

    @field_validator("initial_password")
    @classmethod
    def reject_blank_password(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Initial password must not be blank")
        return value


class AdminProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        return normalize_admin_email(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_profile_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one profile field must be provided")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Name cannot be null")
        if "email" in self.model_fields_set and self.email is None:
            raise ValueError("Email cannot be null")
        return self


class AdminRoleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: AdminRole


class AdminActivationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class AdminActivityValues(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    email: EmailStr | None = None
    role: AdminRole | None = None
    is_active: bool | None = None


class AdminActivityResponse(BaseModel):
    """Names are current account names, not historical snapshots."""

    model_config = ConfigDict(
        extra="forbid",
        from_attributes=True,
    )

    id: uuid.UUID
    actor_admin_id: uuid.UUID | None
    actor_admin_name: str | None = Field(
        description="Current account name; not a historical snapshot."
    )
    target_admin_id: uuid.UUID
    target_admin_name: str = Field(
        description="Current account name; not a historical snapshot."
    )
    action: AdminActivityAction
    source: AdminActivitySource
    before_values: AdminActivityValues | None = None
    after_values: AdminActivityValues | None = None
    created_at: datetime


class AdminActivityListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminActivityResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
