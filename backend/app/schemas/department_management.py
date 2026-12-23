import uuid
from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.models.admin import AdminRole


class DepartmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @field_validator("description", mode="before")
    @classmethod
    def trim_description(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value


class DepartmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    is_active: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("description", mode="before")
    @classmethod
    def trim_description(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one department field must be provided")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Name cannot be null")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("Active status cannot be null")
        return self


class DepartmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class DepartmentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DepartmentResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class DepartmentMemberCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admin_id: uuid.UUID


class DepartmentMemberActivationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class DepartmentMemberResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    department_id: uuid.UUID
    admin_id: uuid.UUID
    name: str
    email: str
    role: AdminRole
    admin_is_active: bool
    is_active: bool
    created_by_admin_id: uuid.UUID | None
    created_at: datetime


class DepartmentMemberListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DepartmentMemberResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class ComplaintCategoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    slug: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    description: str | None = None
    is_active: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @field_validator("slug", mode="before")
    @classmethod
    def normalize_slug(cls, value: str) -> str:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("description", mode="before")
    @classmethod
    def trim_description(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value


class ComplaintCategoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    slug: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    description: str | None = None
    is_active: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("slug", mode="before")
    @classmethod
    def normalize_slug(cls, value: str | None) -> str | None:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("description", mode="before")
    @classmethod
    def trim_description(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one category field must be provided")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Name cannot be null")
        if "slug" in self.model_fields_set and self.slug is None:
            raise ValueError("Slug cannot be null")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("Active status cannot be null")
        return self


class ComplaintCategoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ComplaintCategoryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ComplaintCategoryResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class DepartmentCategoryReplaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_ids: list[uuid.UUID]


class DepartmentCategoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    department_id: uuid.UUID
    category_id: uuid.UUID
    category_name: str
    category_slug: str
    category_is_active: bool
    is_active: bool
    created_at: datetime


class DepartmentCategoryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    items: list[DepartmentCategoryResponse]


class ComplaintDistributionAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    complaint_id: uuid.UUID
    assigned_admin_id: uuid.UUID


class ComplaintDistributionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    assigned_count: int = Field(ge=0)
    eligible_unassigned_complaints_processed: int = Field(ge=0)
    eligible_admin_count: int = Field(ge=0)
    assignments: list[ComplaintDistributionAssignment]
    unassigned_complaint_count: int = Field(ge=0)
    unassigned_due_to_no_eligible_admin: bool
