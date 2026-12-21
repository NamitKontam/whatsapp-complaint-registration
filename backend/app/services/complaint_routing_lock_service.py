from sqlalchemy import func, select
from sqlalchemy.orm import Session

_COMPLAINT_ROUTING_ADVISORY_LOCK_KEY = 6840227781392


def lock_complaint_routing_operations(db: Session) -> None:
    """Serialize manual assignment and automatic workload distribution."""
    db.execute(
        select(func.pg_advisory_xact_lock(_COMPLAINT_ROUTING_ADVISORY_LOCK_KEY))
    )
