import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.user_service import normalize_whatsapp_number


class WorkerOtpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone_number: str = Field(min_length=1, max_length=32)

    @field_validator("phone_number")
    @classmethod
    def normalize_phone_number(cls, value: str) -> str:
        return normalize_whatsapp_number(value)


class WorkerOtpVerifyRequest(WorkerOtpRequest):
    otp: str = Field(pattern=r"^\d{6}$")


class WorkerOtpRequestResponse(BaseModel):
    message: str


class WorkerTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class WorkerProfileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    name: str
    phone_number: str
    department_id: uuid.UUID
    department_name: str
    is_active: bool
