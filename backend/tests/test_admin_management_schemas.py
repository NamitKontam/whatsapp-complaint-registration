from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.admin_validation import normalize_admin_email
from app.models.admin import AdminRole
from app.models.admin_activity_log import AdminActivitySource
from app.schemas.admin_management import (
    AdminAccountResponse,
    AdminActivationUpdateRequest,
    AdminActivityResponse,
    AdminActivityValues,
    AdminCreateRequest,
    AdminProfileUpdateRequest,
    AdminRoleUpdateRequest,
)
from app.services.admin_auth_service import authenticate_admin


def _admin_response_source():
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=uuid4(),
        name="Admin User",
        email="admin@example.com",
        role=AdminRole.ADMIN,
        is_active=True,
        created_at=now,
        updated_at=now,
        password="never-return-this",
        password_hash="never-return-this-either",
    )


def test_valid_admin_creation_normalizes_strings_and_email():
    request = AdminCreateRequest(
        name="  Alex Admin  ",
        email="  ADMIN@Example.COM ",
        initial_password="Abcdefgh1234",
    )

    assert request.name == "Alex Admin"
    assert request.email == "admin@example.com"
    assert request.initial_password == "Abcdefgh1234"


def test_admin_creation_defaults_to_admin_role():
    request = AdminCreateRequest(
        name="Alex Admin",
        email="alex@example.com",
        initial_password="Abcdefgh1234",
    )

    assert request.role is AdminRole.ADMIN


def test_admin_creation_allows_explicit_superadmin_role():
    request = AdminCreateRequest(
        name="Sam Superadmin",
        email="sam@example.com",
        initial_password="Abcdefgh1234",
        role=AdminRole.SUPER_ADMIN,
    )

    assert request.role is AdminRole.SUPER_ADMIN


def test_admin_creation_rejects_invalid_email():
    with pytest.raises(ValidationError):
        AdminCreateRequest(
            name="Alex Admin",
            email="not-an-email",
            initial_password="Abcdefgh1234",
        )


def test_admin_creation_requires_at_least_twelve_password_characters():
    with pytest.raises(ValidationError):
        AdminCreateRequest(
            name="Alex Admin",
            email="alex@example.com",
            initial_password="short-pass",
        )

    request = AdminCreateRequest(
        name="Alex Admin",
        email="alex@example.com",
        initial_password="Abcdefgh1234",
    )
    assert len(request.initial_password) == 12


def test_admin_creation_rejects_whitespace_only_name():
    with pytest.raises(ValidationError):
        AdminCreateRequest(
            name="   ",
            email="alex@example.com",
            initial_password="Abcdefgh1234",
        )


def test_profile_update_accepts_and_normalizes_allowed_fields():
    request = AdminProfileUpdateRequest(
        name="  New Name ",
        email=" New.Email@Example.com ",
    )

    assert request.name == "New Name"
    assert request.email == "new.email@example.com"
    assert request.model_fields_set == {"name", "email"}


def test_profile_update_rejects_empty_or_null_updates():
    with pytest.raises(ValidationError):
        AdminProfileUpdateRequest()

    with pytest.raises(ValidationError):
        AdminProfileUpdateRequest(name=None)


def test_profile_update_allows_omitted_name_when_email_is_supplied():
    request = AdminProfileUpdateRequest(email="updated@example.com")

    assert request.model_fields_set == {"email"}
    assert request.email == "updated@example.com"


def test_profile_update_allows_omitted_email_when_name_is_supplied():
    request = AdminProfileUpdateRequest(name="Updated Name")

    assert request.model_fields_set == {"name"}
    assert request.name == "Updated Name"


@pytest.mark.parametrize(
    "values",
    [
        {"email": None},
        {"name": None, "email": None},
    ],
)
def test_profile_update_rejects_explicit_null_email_and_both_null_fields(values):
    with pytest.raises(ValidationError):
        AdminProfileUpdateRequest.model_validate(values)


def test_profile_update_dump_excludes_unset_fields():
    request = AdminProfileUpdateRequest(name="Updated Name")

    assert request.model_dump(exclude_unset=True) == {"name": "Updated Name"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("role", AdminRole.SUPER_ADMIN),
        ("is_active", False),
        ("password", "Abcdefgh1234"),
        ("password_hash", "secret-hash"),
    ],
)
def test_profile_update_forbids_protected_fields(field, value):
    with pytest.raises(ValidationError):
        AdminProfileUpdateRequest.model_validate(
            {"name": "New Name", field: value}
        )


def test_create_and_role_update_reject_invalid_roles():
    with pytest.raises(ValidationError):
        AdminCreateRequest(
            name="Alex Admin",
            email="alex@example.com",
            initial_password="Abcdefgh1234",
            role="SUPERADMIN",
        )

    with pytest.raises(ValidationError):
        AdminRoleUpdateRequest(role="OWNER")


def test_valid_role_and_activation_requests():
    role_request = AdminRoleUpdateRequest(role=AdminRole.SUPER_ADMIN)
    activation_request = AdminActivationUpdateRequest(is_active=False)

    assert role_request.role is AdminRole.SUPER_ADMIN
    assert activation_request.is_active is False


def test_admin_response_serialization_excludes_password_fields():
    response = AdminAccountResponse.model_validate(_admin_response_source())
    serialized = response.model_dump()

    assert serialized["id"] == response.id
    assert "password" not in serialized
    assert "password_hash" not in serialized


def test_admin_activity_response_values_cannot_include_password_fields():
    with pytest.raises(ValidationError):
        AdminActivityValues.model_validate(
            {
                "role": AdminRole.ADMIN,
                "password_hash": "secret-hash",
            }
        )

    now = datetime.now(UTC)
    response = AdminActivityResponse(
        id=uuid4(),
        actor_admin_id=uuid4(),
        actor_admin_name="Actor Admin",
        target_admin_id=uuid4(),
        target_admin_name="Target Admin",
        action="PROFILE_UPDATED",
        source=AdminActivitySource.API,
        before_values={"name": "Old Name"},
        after_values={"name": "New Name"},
        created_at=now,
    )
    serialized = response.model_dump()

    assert set(serialized) == {
        "id",
        "actor_admin_id",
        "actor_admin_name",
        "target_admin_id",
        "target_admin_name",
        "action",
        "source",
        "before_values",
        "after_values",
        "created_at",
    }
    assert response.actor_admin_name == "Actor Admin"
    assert response.target_admin_name == "Target Admin"
    assert response.source is AdminActivitySource.API
    assert "password" not in serialized
    assert "password_hash" not in serialized
    assert "password_hash" not in serialized["after_values"]


def test_bootstrap_activity_response_has_null_actor_and_current_target_name():
    response = AdminActivityResponse(
        id=uuid4(),
        actor_admin_id=None,
        actor_admin_name=None,
        target_admin_id=uuid4(),
        target_admin_name="Current Target Name",
        action="ADMIN_CREATED",
        source=AdminActivitySource.BOOTSTRAP,
        created_at=datetime.now(UTC),
    )

    assert response.actor_admin_id is None
    assert response.actor_admin_name is None
    assert response.source is AdminActivitySource.BOOTSTRAP
    assert response.target_admin_name == "Current Target Name"


@pytest.mark.parametrize(
    "sensitive_key",
    [
        "password",
        "password_hash",
        "access_token",
        "refresh_token",
        "token",
        "credentials",
    ],
)
def test_admin_activity_values_reject_sensitive_keys(sensitive_key):
    with pytest.raises(ValidationError):
        AdminActivityValues.model_validate(
            {
                "name": "Alex Admin",
                "email": "alex@example.com",
                "role": AdminRole.ADMIN,
                "is_active": True,
                sensitive_key: "sensitive-value",
            }
        )


def test_admin_activity_values_accept_safe_fields():
    values = AdminActivityValues.model_validate(
        {
            "name": "Alex Admin",
            "email": "alex@example.com",
            "role": AdminRole.ADMIN,
            "is_active": True,
        }
    )

    assert values.name == "Alex Admin"
    assert values.email == "alex@example.com"
    assert values.role is AdminRole.ADMIN
    assert values.is_active is True


def test_login_and_admin_management_share_email_normalization():
    email = "  ADMIN@Example.COM "
    request = AdminCreateRequest(
        name="Alex Admin",
        email=email,
        initial_password="Abcdefgh1234",
    )

    class QueryCapture:
        statement = None

        def scalar(self, statement):
            self.statement = statement

    db = QueryCapture()
    assert authenticate_admin(db, email, "unused-password") is None
    login_query_email = next(iter(db.statement.compile().params.values()))

    assert normalize_admin_email(email) == request.email
    assert login_query_email == request.email
