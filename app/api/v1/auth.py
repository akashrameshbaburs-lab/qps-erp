from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.db.session import get_db
from app.models.models import User
from app.schemas.schemas import LoginIn, TokenOut, UserCreate, UserOut
from app.core.security import hash_password, verify_password, create_access_token
from app.core.errors import AppError
from app.api.deps import get_current_user, require_roles
from app.services.common import audit

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/register", response_model=UserOut, status_code=201)
def register(payload: UserCreate, db: Session = Depends(get_db), admin: User = Depends(require_roles("ADMIN"))):
    exists = db.scalar(select(User).where(User.email == payload.email.lower()))
    if exists:
        raise AppError(409, "conflict", "Email already registered")
    user = User(email=payload.email.lower(), full_name=payload.full_name, password_hash=hash_password(payload.password), role=payload.role)
    db.add(user)
    db.flush()
    audit(db, admin.id, "user.create", "user", user.id, f"role={user.role}")
    return user

@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    if not user.is_active:
        raise AppError(403, "inactive_user", "User is inactive")
    token = create_access_token(str(user.id), user.role)
    return TokenOut(access_token=token)

@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
