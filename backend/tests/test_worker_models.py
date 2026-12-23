from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.department import Department
from app.models.worker import Worker


def _create_department(db_session):
    department = Department(name=f"Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    return department


def test_create_worker_with_defaults(db_session):
    department = _create_department(db_session)
    worker = Worker(
        name="Example Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department=department,
    )

    db_session.add(worker)
    db_session.flush()
    db_session.refresh(worker)

    assert worker.id is not None
    assert worker.name == "Example Worker"
    assert worker.department_id == department.id
    assert worker.is_active is True
    assert worker.created_at is not None
    assert worker.updated_at is not None


@pytest.mark.parametrize("required_field", ["name", "phone_number", "department_id"])
def test_worker_required_fields_reject_null(db_session, required_field):
    department = _create_department(db_session)
    values = {
        "name": "Example Worker",
        "phone_number": f"+1555{uuid4().int % 10**7:07d}",
        "department_id": department.id,
    }
    values[required_field] = None
    worker = Worker(**values)

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(worker)
        db_session.flush()


def test_worker_phone_number_must_be_unique(db_session):
    department = _create_department(db_session)
    phone_number = f"+1555{uuid4().int % 10**7:07d}"
    db_session.add(
        Worker(
            name="First Worker",
            phone_number=phone_number,
            department=department,
        )
    )
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            Worker(
                name="Second Worker",
                phone_number=phone_number,
                department=department,
            )
        )
        db_session.flush()


def test_worker_department_foreign_key_rejects_unknown_id(db_session):
    worker = Worker(
        name="Example Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department_id=uuid4(),
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(worker)
        db_session.flush()


def test_worker_relationship_with_department(db_session):
    department = _create_department(db_session)
    worker = Worker(
        name="Example Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department=department,
    )
    db_session.add(worker)
    db_session.flush()

    assert worker.department is department
    assert worker in department.workers


def test_department_deletion_is_restricted_by_workers(db_session):
    department = _create_department(db_session)
    worker = Worker(
        name="Example Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department=department,
    )
    db_session.add(worker)
    db_session.commit()

    db_session.delete(department)
    with pytest.raises(IntegrityError):
        db_session.flush()
