from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import User
from app.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: DbSession,
) -> User:
    if credentials is None:
        raise AppError(401, "missing_token", "Authorization bearer token is required")
    payload = decode_access_token(credentials.credentials)
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AppError(401, "invalid_token", "Access token subject is invalid") from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError(401, "invalid_token", "User is missing or inactive")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: str) -> Callable[..., User]:
    allowed = set(roles)

    def dependency(current_user: CurrentUser) -> User:
        if current_user.role not in allowed:
            raise AppError(
                403,
                "forbidden",
                "You do not have permission to perform this action",
                {"required_roles": sorted(allowed), "your_role": current_user.role},
            )
        return current_user

    return dependency


AdminUser = Annotated[User, Depends(require_roles("ADMIN"))]
ManagerUser = Annotated[User, Depends(require_roles("ADMIN", "MANAGER"))]
StaffUser = Annotated[User, Depends(require_roles("ADMIN", "MANAGER", "CLERK"))]
