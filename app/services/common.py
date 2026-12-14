from sqlalchemy.orm import Session
from sqlalchemy import select, func
from app.models.models import AuditLog, IdempotencyKey
from app.core.errors import AppError

def audit(db: Session, actor_user_id: int | None, action: str, entity_type: str, entity_id: str, details: str = ""):
    db.add(AuditLog(actor_user_id=actor_user_id, action=action, entity_type=entity_type, entity_id=str(entity_id), details=details))

def paginate(query, db: Session, page: int, page_size: int):
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.execute(query.offset((page - 1) * page_size).limit(page_size)).scalars().all()
    return items, {"page": page, "page_size": page_size, "total": int(total or 0)}

def check_idempotency(db: Session, key: str | None, route: str, user_id: int):
    if not key:
        return None
    row = db.execute(select(IdempotencyKey).where(IdempotencyKey.key == key, IdempotencyKey.route == route, IdempotencyKey.user_id == user_id)).scalar_one_or_none()
    if row:
        return row.response_status, row.response_body
    return None

def store_idempotency(db: Session, key: str | None, route: str, user_id: int, status: int, body: dict):
    if not key:
        return
    db.add(IdempotencyKey(key=key, route=route, user_id=user_id, response_status=status, response_body=body))
    db.flush()
