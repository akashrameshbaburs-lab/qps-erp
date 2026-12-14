from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import AdminUser, DbSession
from app.errors import AppError
from app.models import User
from app.pagination import apply_sort, count_rows
from app.schemas import Page, PageNum, PageSize, Role, UserCreate, UserOut, UserUpdate, make_page
from app.security import hash_password

router = APIRouter(prefix="/users", tags=["users"])

SORTABLE = {"email": User.email, "role": User.role, "created_at": User.created_at, "id": User.id}


@router.get("", response_model=Page[UserOut])
def list_users(
    db: DbSession,
    _: AdminUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    q: str | None = Query(default=None, max_length=120),
    role: Role | None = None,
    is_active: bool | None = None,
    sort: str = "email",
) -> Page[UserOut]:
    stmt = select(User)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(User.email.ilike(pattern) | User.full_name.ilike(pattern))
    if role:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "email")
    users = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([UserOut.model_validate(u) for u in users], total, page, page_size)


@router.post("", response_model=UserOut, status_code=201)
def create_user(payload: UserCreate, db: DbSession, _: AdminUser) -> User:
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise AppError(409, "email_taken", "A user with this email already exists")
    user = User(
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, payload: UserUpdate, db: DbSession, admin: AdminUser) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise AppError(404, "user_not_found", f"User {user_id} does not exist")
    data = payload.model_dump(exclude_unset=True)
    if user.id == admin.id and data.get("is_active") is False:
        raise AppError(409, "cannot_deactivate_self", "You cannot deactivate your own account")
    if "password" in data:
        user.password_hash = hash_password(data.pop("password"))
    for field, value in data.items():
        setattr(user, field, value)
    db.flush()
    return user
