from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import CurrentUser, DbSession, ManagerUser
from app.errors import AppError
from app.models import Warehouse
from app.pagination import apply_sort, count_rows
from app.schemas import (
    Page,
    PageNum,
    PageSize,
    WarehouseCreate,
    WarehouseOut,
    WarehouseUpdate,
    make_page,
)

router = APIRouter(prefix="/warehouses", tags=["warehouses"])

SORTABLE = {"code": Warehouse.code, "name": Warehouse.name, "created_at": Warehouse.created_at}


def get_warehouse_or_404(db: DbSession, warehouse_id: int) -> Warehouse:
    warehouse = db.get(Warehouse, warehouse_id)
    if warehouse is None:
        raise AppError(404, "warehouse_not_found", f"Warehouse {warehouse_id} does not exist")
    return warehouse


@router.get("", response_model=Page[WarehouseOut])
def list_warehouses(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    q: str | None = Query(default=None, max_length=160),
    is_active: bool | None = None,
    sort: str = "code",
) -> Page[WarehouseOut]:
    stmt = select(Warehouse)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(Warehouse.code.ilike(pattern) | Warehouse.name.ilike(pattern))
    if is_active is not None:
        stmt = stmt.where(Warehouse.is_active.is_(is_active))
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "code")
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([WarehouseOut.model_validate(w) for w in rows], total, page, page_size)


@router.post("", response_model=WarehouseOut, status_code=201)
def create_warehouse(payload: WarehouseCreate, db: DbSession, _: ManagerUser) -> Warehouse:
    if db.scalar(select(Warehouse).where(Warehouse.code == payload.code)):
        raise AppError(409, "code_taken", "A warehouse with this code already exists")
    warehouse = Warehouse(
        code=payload.code,
        name=payload.name,
        location=payload.location,
        is_active=payload.is_active,
    )
    db.add(warehouse)
    db.flush()
    return warehouse


@router.get("/{warehouse_id}", response_model=WarehouseOut)
def get_warehouse(warehouse_id: int, db: DbSession, _: CurrentUser) -> Warehouse:
    return get_warehouse_or_404(db, warehouse_id)


@router.patch("/{warehouse_id}", response_model=WarehouseOut)
def update_warehouse(
    warehouse_id: int, payload: WarehouseUpdate, db: DbSession, _: ManagerUser
) -> Warehouse:
    warehouse = get_warehouse_or_404(db, warehouse_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(warehouse, field, value)
    db.flush()
    return warehouse
