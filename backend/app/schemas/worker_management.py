import uuid
from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.core.admin_validation import normalize_admin_email
from app.services.user_service import normalize_whatsapp_number


class WorkerCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    phone_number: str = Field(min_length=1, max_length=32)
    email: EmailStr | None = Field(default=None, max_length=255)
    department_id: uuid.UUID
    whatsapp_notification_consent: bool = False
    whatsapp_notification_consent_source: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @field_validator("phone_number")
    @classmethod
    def normalize_phone_number(cls, value: str) -> str:
        return normalize_whatsapp_number(value)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if not isinstance(value, str):
            return value
        normalized = normalize_admin_email(value)
        return normalized or None

    @field_validator("whatsapp_notification_consent_source", mode="before")
    @classmethod
    def trim_consent_source(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_consent_source(self):
        if (
            self.whatsapp_notification_consent_source is not None
            and not self.whatsapp_notification_consent
        ):
            raise ValueError(
                "Consent source can only be provided with explicit consent"
            )
        return self


class WorkerUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    phone_number: str | None = Field(default=None, min_length=1, max_length=32)
    email: EmailStr | None = Field(default=None, max_length=255)
    department_id: uuid.UUID | None = None
    whatsapp_notification_consent: bool | None = None
    whatsapp_notification_consent_source: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("phone_number")
    @classmethod
    def normalize_phone_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_whatsapp_number(value)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if not isinstance(value, str):
            return value
        normalized = normalize_admin_email(value)
        return normalized or None

    @field_validator("whatsapp_notification_consent_source", mode="before")
    @classmethod
    def trim_consent_source(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one worker field must be provided")
        for field in (
            "name",
            "phone_number",
            "department_id",
            "whatsapp_notification_consent",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if (
            self.whatsapp_notification_consent_source is not None
            and self.whatsapp_notification_consent is not True
        ):
            raise ValueError(
                "Consent source can only be provided when granting consent"
            )
        return self


class WorkerStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class WorkerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    name: str
    phone_number: str
    email: str | None
    department_id: uuid.UUID
    is_active: bool
    whatsapp_notification_consent: bool
    whatsapp_notification_consent_at: datetime | None
    whatsapp_notification_consent_source: str | None
    whatsapp_notification_consent_revoked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkerListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[WorkerResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
