from sqlalchemy.orm import Session
from sqlalchemy import select, func
from app.models.models import StockMovement, Product, Warehouse
from app.core.errors import AppError

def get_stock(db: Session, warehouse_id: int, product_id: int) -> int:
    qty = db.scalar(select(func.coalesce(func.sum(StockMovement.qty_delta), 0)).where(
        StockMovement.warehouse_id == warehouse_id, StockMovement.product_id == product_id))
    return int(qty or 0)

def add_movement(db: Session, *, warehouse_id: int, product_id: int, qty_delta: int, reason: str, ref_type: str, ref_id: int | None):
    if not db.get(Warehouse, warehouse_id):
        raise AppError(404, "not_found", "Warehouse not found")
    if not db.get(Product, product_id):
        raise AppError(404, "not_found", "Product not found")
    if qty_delta == 0:
        raise AppError(400, "invalid_qty", "qty_delta cannot be zero")
    # Guard: do not allow negative resulting stock for issues
    if qty_delta < 0:
        current = get_stock(db, warehouse_id, product_id)
        if current + qty_delta < 0:
            raise AppError(409, "insufficient_stock", f"Insufficient stock: have {current}, need {abs(qty_delta)}")
    mv = StockMovement(warehouse_id=warehouse_id, product_id=product_id, qty_delta=qty_delta, reason=reason, ref_type=ref_type, ref_id=ref_id)
    db.add(mv)
    db.flush()
    return mv
