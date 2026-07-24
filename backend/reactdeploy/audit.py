from __future__ import annotations

from sqlalchemy.orm import Session

from .models import AuditEvent, User


def audit(
    db: Session,
    action: str,
    target_type: str,
    target_id: str | None,
    actor: User | None = None,
    result: str = "success",
    detail: str | None = None,
) -> None:
    db.add(
        AuditEvent(
            actor_id=actor.id if actor else None,
            action=action,
            target_type=target_type,
            target_id=target_id,
            result=result,
            detail=detail,
        )
    )
    db.commit()
