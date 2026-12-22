import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.worker_jwt import decode_worker_access_token
from app.db.session import get_db
from app.models.worker import Worker

worker_bearer_scheme = HTTPBearer(auto_error=False)


def get_current_worker(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        worker_bearer_scheme
    ),
    db: Session = Depends(get_db),
) -> Worker:
    """Authenticate an active Worker independently of Admin credentials."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    payload = decode_worker_access_token(credentials.credentials)
    if payload is None:
        raise unauthorized

    try:
        worker_id = uuid.UUID(payload["sub"])
    except (ValueError, TypeError):
        raise unauthorized from None

    worker = db.scalar(
        select(Worker)
        .options(joinedload(Worker.department))
        .where(Worker.id == worker_id)
    )
    if (
        worker is None
        or not worker.is_active
        or worker.token_version != payload["token_version"]
    ):
        raise unauthorized

    return worker
