from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Product, StockMovement, Warehouse

NET_QUANTITY = func.coalesce(func.sum(StockMovement.direction * StockMovement.quantity), 0)


def stock_quantity(db: Session, product_id: int, warehouse_id: int) -> int:
    value = db.scalar(
        select(NET_QUANTITY).where(
            StockMovement.product_id == product_id,
            StockMovement.warehouse_id == warehouse_id,
        )
    )
    return int(value or 0)


def stock_by_product(
    db: Session, product_ids: list[int], warehouse_id: int | None = None
) -> dict[int, int]:
    if not product_ids:
        return {}
    stmt: Select[Any] = (
        select(StockMovement.product_id, NET_QUANTITY)
        .where(StockMovement.product_id.in_(product_ids))
        .group_by(StockMovement.product_id)
    )
    if warehouse_id is not None:
        stmt = stmt.where(StockMovement.warehouse_id == warehouse_id)
    return {int(pid): int(qty or 0) for pid, qty in db.execute(stmt).all()}


def record_movement(
    db: Session,
    *,
    product_id: int,
    warehouse_id: int,
    movement_type: str,
    direction: int,
    quantity: int,
    unit_cost: Decimal | None = None,
    reference_type: str = "manual",
    reference_id: int | None = None,
    note: str | None = None,
    created_by: int | None = None,
) -> StockMovement:
    if direction not in (1, -1):
        raise AppError(422, "invalid_direction", "Direction must be 1 or -1")
    if quantity <= 0:
        raise AppError(422, "invalid_quantity", "Quantity must be greater than zero")
    movement = StockMovement(
        product_id=product_id,
        warehouse_id=warehouse_id,
        movement_type=movement_type,
        direction=direction,
        quantity=quantity,
        unit_cost=unit_cost,
        reference_type=reference_type,
        reference_id=reference_id,
        note=note,
        created_by=created_by,
    )
    db.add(movement)
    return movement


def require_product(db: Session, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise AppError(404, "product_not_found", f"Product {product_id} does not exist")
    return product


def require_warehouse(db: Session, warehouse_id: int) -> Warehouse:
    warehouse = db.get(Warehouse, warehouse_id)
    if warehouse is None:
        raise AppError(404, "warehouse_not_found", f"Warehouse {warehouse_id} does not exist")
    return warehouse
