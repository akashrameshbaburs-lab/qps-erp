from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import CurrentUser, DbSession, ManagerUser
from app.errors import AppError
from app.models import Supplier
from app.pagination import apply_sort, count_rows
from app.schemas import (
    MessageOut,
    Page,
    PageNum,
    PageSize,
    SupplierCreate,
    SupplierOut,
    SupplierUpdate,
    make_page,
)

router = APIRouter(prefix="/suppliers", tags=["suppliers"])

SORTABLE = {
    "code": Supplier.code,
    "name": Supplier.name,
    "payment_terms_days": Supplier.payment_terms_days,
    "created_at": Supplier.created_at,
    "id": Supplier.id,
}


def get_supplier_or_404(db: DbSession, supplier_id: int) -> Supplier:
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise AppError(404, "supplier_not_found", f"Supplier {supplier_id} does not exist")
    return supplier


@router.get("", response_model=Page[SupplierOut])
def list_suppliers(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    q: str | None = Query(default=None, max_length=160),
    is_active: bool | None = None,
    sort: str = "code",
) -> Page[SupplierOut]:
    stmt = select(Supplier)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            Supplier.code.ilike(pattern)
            | Supplier.name.ilike(pattern)
            | Supplier.email.ilike(pattern)
        )
    if is_active is not None:
        stmt = stmt.where(Supplier.is_active.is_(is_active))
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "code")
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([SupplierOut.model_validate(s) for s in rows], total, page, page_size)


@router.post("", response_model=SupplierOut, status_code=201)
def create_supplier(payload: SupplierCreate, db: DbSession, _: ManagerUser) -> Supplier:
    if db.scalar(select(Supplier).where(Supplier.code == payload.code)):
        raise AppError(409, "code_taken", "A supplier with this code already exists")
    supplier = Supplier(
        code=payload.code,
        name=payload.name,
        email=payload.email.lower(),
        phone=payload.phone,
        payment_terms_days=payload.payment_terms_days,
        is_active=payload.is_active,
    )
    db.add(supplier)
    db.flush()
    return supplier


@router.get("/{supplier_id}", response_model=SupplierOut)
def get_supplier(supplier_id: int, db: DbSession, _: CurrentUser) -> Supplier:
    return get_supplier_or_404(db, supplier_id)


@router.patch("/{supplier_id}", response_model=SupplierOut)
def update_supplier(
    supplier_id: int, payload: SupplierUpdate, db: DbSession, _: ManagerUser
) -> Supplier:
    supplier = get_supplier_or_404(db, supplier_id)
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"]:
        data["email"] = data["email"].lower()
    for field, value in data.items():
        setattr(supplier, field, value)
    db.flush()
    return supplier


@router.delete("/{supplier_id}", response_model=MessageOut)
def deactivate_supplier(supplier_id: int, db: DbSession, _: ManagerUser) -> MessageOut:
    supplier = get_supplier_or_404(db, supplier_id)
    supplier.is_active = False
    db.flush()
    return MessageOut(message="Supplier deactivated")
