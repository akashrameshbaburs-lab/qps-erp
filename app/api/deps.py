from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.models import User
from app.core.security import decode_access_token
from app.core.errors import AppError

bearer = HTTPBearer(auto_error=False)

def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise AppError(401, "unauthorized", "Missing bearer token")
    try:
        payload = decode_access_token(creds.credentials)
    except Exception:
        raise AppError(401, "unauthorized", "Invalid or expired token")
    user = db.get(User, int(payload.get("sub", 0)))
    if not user or not user.is_active:
        raise AppError(401, "unauthorized", "User not found or inactive")
    return user

def require_roles(*roles: str):
    def dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise AppError(403, "forbidden", f"Role {user.role} not allowed")
        return user
    return dep

def get_idempotency_key(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> str | None:
    return idempotency_key
