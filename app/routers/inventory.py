from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.deps import CurrentUser, DbSession, ManagerUser
from app.errors import AppError
from app.models import Product, StockMovement, Warehouse
from app.pagination import apply_sort, count_rows
from app.schemas import (
    AdjustmentIn,
    MovementOut,
    MovementType,
    Page,
    PageNum,
    PageSize,
    StockLevelOut,
    make_page,
)
from app.services.money import money
from app.services.stock import (
    NET_QUANTITY,
    record_movement,
    require_product,
    require_warehouse,
    stock_quantity,
)

router = APIRouter(prefix="/inventory", tags=["inventory"])

MOVEMENT_SORTABLE = {"created_at": StockMovement.created_at, "quantity": StockMovement.quantity}


@router.get("", response_model=Page[StockLevelOut])
def list_stock_levels(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    product_id: int | None = Query(default=None, gt=0),
    warehouse_id: int | None = Query(default=None, gt=0),
    below_reorder: bool = False,
    sort: str = "sku",
) -> Page[StockLevelOut]:
    stmt = (
        select(
            Product.id,
            Product.sku,
            Product.name,
            Product.reorder_level,
            Warehouse.id,
            Warehouse.code,
            NET_QUANTITY.label("quantity"),
        )
        .join(StockMovement, StockMovement.product_id == Product.id)
        .join(Warehouse, Warehouse.id == StockMovement.warehouse_id)
        .group_by(
            Product.id,
            Product.sku,
            Product.name,
            Product.reorder_level,
            Warehouse.id,
            Warehouse.code,
        )
    )
    if product_id:
        stmt = stmt.where(Product.id == product_id)
    if warehouse_id:
        stmt = stmt.where(Warehouse.id == warehouse_id)
    if below_reorder:
        stmt = stmt.having(NET_QUANTITY < Product.reorder_level)
    total = count_rows(db, stmt)
    sort_map = {
        "sku": Product.sku,
        "name": Product.name,
        "quantity": NET_QUANTITY,
        "warehouse": Warehouse.code,
    }
    stmt = apply_sort(stmt, sort, sort_map, "sku")
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    items = [
        StockLevelOut(
            product_id=row[0],
            sku=row[1],
            product_name=row[2],
            warehouse_id=row[4],
            warehouse_code=row[5],
            quantity=int(row[6]),
        )
        for row in rows
    ]
    return make_page(items, total, page, page_size)


@router.get("/movements", response_model=Page[MovementOut])
def list_movements(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 50,
    product_id: int | None = Query(default=None, gt=0),
    warehouse_id: int | None = Query(default=None, gt=0),
    movement_type: MovementType | None = None,
    reference_type: str | None = Query(default=None, max_length=40),
    sort: str = "-created_at",
) -> Page[MovementOut]:
    stmt = select(StockMovement).options(
        joinedload(StockMovement.product), joinedload(StockMovement.warehouse)
    )
    if product_id:
        stmt = stmt.where(StockMovement.product_id == product_id)
    if warehouse_id:
        stmt = stmt.where(StockMovement.warehouse_id == warehouse_id)
    if movement_type:
        stmt = stmt.where(StockMovement.movement_type == movement_type)
    if reference_type:
        stmt = stmt.where(StockMovement.reference_type == reference_type)
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, MOVEMENT_SORTABLE, "-created_at").order_by(
        StockMovement.id.desc()
    )
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page(
        [MovementOut.model_validate(m) for m in rows], total, page, page_size
    )


@router.post("/adjustments", response_model=MovementOut, status_code=201)
def create_adjustment(payload: AdjustmentIn, db: DbSession, user: ManagerUser) -> StockMovement:
    product = require_product(db, payload.product_id)
    warehouse = require_warehouse(db, payload.warehouse_id)
    if not product.is_active:
        raise AppError(409, "product_inactive", "Cannot adjust stock for an inactive product")
    if not warehouse.is_active:
        raise AppError(409, "warehouse_inactive", "Cannot adjust stock in an inactive warehouse")
    if payload.direction == -1:
        available = stock_quantity(db, payload.product_id, payload.warehouse_id)
        if payload.quantity > available:
            raise AppError(
                409,
                "insufficient_stock",
                "Adjustment would make stock negative",
                {"available": available, "requested": payload.quantity},
            )
    movement = record_movement(
        db,
        product_id=payload.product_id,
        warehouse_id=payload.warehouse_id,
        movement_type="ADJUSTMENT",
        direction=payload.direction,
        quantity=payload.quantity,
        unit_cost=money(payload.unit_cost) if payload.unit_cost is not None else None,
        reference_type="manual",
        note=payload.note,
        created_by=user.id,
    )
    db.flush()
    db.refresh(movement)
    return movement


@router.get("/summary", response_model=list[StockLevelOut])
def stock_summary(
    db: DbSession,
    _: CurrentUser,
    warehouse_id: int | None = Query(default=None, gt=0),
) -> list[StockLevelOut]:
    stmt = (
        select(
            Product.id,
            Product.sku,
            Product.name,
            Warehouse.id,
            Warehouse.code,
            NET_QUANTITY.label("quantity"),
        )
        .join(StockMovement, StockMovement.product_id == Product.id)
        .join(Warehouse, Warehouse.id == StockMovement.warehouse_id)
        .group_by(Product.id, Product.sku, Product.name, Warehouse.id, Warehouse.code)
        .order_by(Product.sku)
    )
    if warehouse_id:
        stmt = stmt.where(Warehouse.id == warehouse_id)
    rows = db.execute(stmt).all()
    return [
        StockLevelOut(
            product_id=row[0],
            sku=row[1],
            product_name=row[2],
            warehouse_id=row[3],
            warehouse_code=row[4],
            quantity=int(row[5]),
        )
        for row in rows
    ]


@router.get("/movements/{movement_id}", response_model=MovementOut)
def get_movement(movement_id: int, db: DbSession, _: CurrentUser) -> StockMovement:
    movement = db.scalar(
        select(StockMovement)
        .options(joinedload(StockMovement.product), joinedload(StockMovement.warehouse))
        .where(StockMovement.id == movement_id)
    )
    if movement is None:
        raise AppError(404, "movement_not_found", f"Movement {movement_id} does not exist")
    return movement
