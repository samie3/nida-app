"""Write audit-log rows (PDPL: who did what, when)."""

from sqlalchemy.orm import Session

from app.models import AuditLog


def audit(db: Session, ctx, action: str, entity: str = "", entity_id=None, **meta) -> None:
    db.add(
        AuditLog(
            org_id=ctx.org_id,
            user_id=ctx.user.id if ctx.user else None,
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id else None,
            meta={k: v for k, v in meta.items() if v is not None},
            ip=ctx.ip,
        )
    )
