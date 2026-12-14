from datetime import date
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.deps import CurrentUser, DbSession, ManagerUser
from app.errors import AppError
from app.models import Product, PurchaseOrder, PurchaseOrderLine, Supplier, Warehouse
from app.pagination import apply_sort, count_rows
from app.schemas import (
    Page,
    PageNum,
    PageSize,
    POCreate,
    POStatus,
    PurchaseOrderOut,
    make_page,
)
from app.services.money import money
from app.services.stock import record_movement

router = APIRouter(prefix="/purchase-orders", tags=["purchase-orders"])

SORTABLE = {
    "number": PurchaseOrder.number,
    "order_date": PurchaseOrder.order_date,
    "total_amount": PurchaseOrder.total_amount,
    "created_at": PurchaseOrder.created_at,
    "id": PurchaseOrder.id,
}


def _po_stmt():
    return select(PurchaseOrder).options(
        joinedload(PurchaseOrder.supplier),
        joinedload(PurchaseOrder.warehouse),
        selectinload(PurchaseOrder.lines).joinedload(PurchaseOrderLine.product),
    )


def get_po_or_404(db: DbSession, po_id: int) -> PurchaseOrder:
    po = db.scalar(_po_stmt().where(PurchaseOrder.id == po_id))
    if po is None:
        raise AppError(404, "purchase_order_not_found", f"Purchase order {po_id} does not exist")
    return po


def _assign_number(db: DbSession, po: PurchaseOrder, when: date) -> None:
    po.number = f"TMP-{uuid4().hex}"
    db.flush()
    po.number = f"PO-{when.year}-{po.id:06d}"


@router.get("", response_model=Page[PurchaseOrderOut])
def list_purchase_orders(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    status: POStatus | None = None,
    supplier_id: int | None = Query(default=None, gt=0),
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str = "-order_date",
) -> Page[PurchaseOrderOut]:
    stmt = _po_stmt()
    if status:
        stmt = stmt.where(PurchaseOrder.status == status)
    if supplier_id:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
    if date_from:
        stmt = stmt.where(PurchaseOrder.order_date >= date_from)
    if date_to:
        stmt = stmt.where(PurchaseOrder.order_date <= date_to)
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "-order_date").order_by(PurchaseOrder.id.desc())
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page(
        [PurchaseOrderOut.model_validate(po) for po in rows], total, page, page_size
    )


@router.post("", response_model=PurchaseOrderOut, status_code=201)
def create_purchase_order(
    payload: POCreate, db: DbSession, user: ManagerUser
) -> PurchaseOrder:
    supplier = db.get(Supplier, payload.supplier_id)
    if supplier is None:
        raise AppError(404, "supplier_not_found", "Supplier does not exist")
    if not supplier.is_active:
        raise AppError(409, "supplier_inactive", "Supplier is inactive")
    warehouse = db.get(Warehouse, payload.warehouse_id)
    if warehouse is None:
        raise AppError(404, "warehouse_not_found", "Warehouse does not exist")
    if not warehouse.is_active:
        raise AppError(409, "warehouse_inactive", "Warehouse is inactive")

    order_date = payload.order_date or date.today()
    po = PurchaseOrder(
        number=f"TMP-{uuid4().hex}",
        supplier_id=supplier.id,
        supplier=supplier,
        warehouse_id=warehouse.id,
        warehouse=warehouse,
        status="DRAFT",
        order_date=order_date,
        expected_date=payload.expected_date,
        notes=payload.notes,
        created_by=user.id,
    )
    total = Decimal("0.00")
    for line in payload.lines:
        product = db.get(Product, line.product_id)
        if product is None:
            raise AppError(404, "product_not_found", f"Product {line.product_id} does not exist")
        if not product.is_active:
            raise AppError(409, "product_inactive", f"Product {product.sku} is inactive")
        line_total = money(Decimal(line.quantity) * money(line.unit_cost))
        total += line_total
        po.lines.append(
            PurchaseOrderLine(
                product_id=product.id,
                product=product,
                quantity=line.quantity,
                unit_cost=money(line.unit_cost),
                line_total=line_total,
            )
        )
    po.total_amount = money(total)
    db.add(po)
    _assign_number(db, po, order_date)
    db.flush()
    return get_po_or_404(db, po.id)


@router.get("/{po_id}", response_model=PurchaseOrderOut)
def get_purchase_order(po_id: int, db: DbSession, _: CurrentUser) -> PurchaseOrder:
    return get_po_or_404(db, po_id)


@router.post("/{po_id}/approve", response_model=PurchaseOrderOut)
def approve_purchase_order(po_id: int, db: DbSession, _: ManagerUser) -> PurchaseOrder:
    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.id == po_id).with_for_update())
    if po is None:
        raise AppError(404, "purchase_order_not_found", f"Purchase order {po_id} does not exist")
    if po.status != "DRAFT":
        raise AppError(
            409,
            "invalid_transition",
            f"Cannot approve a purchase order in status {po.status}",
            {"allowed_from": ["DRAFT"], "current": po.status},
        )
    po.status = "APPROVED"
    db.flush()
    return get_po_or_404(db, po_id)


@router.post("/{po_id}/receive", response_model=PurchaseOrderOut)
def receive_purchase_order(po_id: int, db: DbSession, user: ManagerUser) -> PurchaseOrder:
    po = db.scalar(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.lines))
        .where(PurchaseOrder.id == po_id)
        .with_for_update()
    )
    if po is None:
        raise AppError(404, "purchase_order_not_found", f"Purchase order {po_id} does not exist")
    if po.status != "APPROVED":
        raise AppError(
            409,
            "invalid_transition",
            f"Cannot receive a purchase order in status {po.status}",
            {"allowed_from": ["APPROVED"], "current": po.status},
        )
    for line in po.lines:
        record_movement(
            db,
            product_id=line.product_id,
            warehouse_id=po.warehouse_id,
            movement_type="RECEIPT",
            direction=1,
            quantity=line.quantity,
            unit_cost=line.unit_cost,
            reference_type="purchase_order",
            reference_id=po.id,
            note=f"Receipt for {po.number}",
            created_by=user.id,
        )
    po.status = "RECEIVED"
    db.flush()
    return get_po_or_404(db, po_id)


@router.post("/{po_id}/close", response_model=PurchaseOrderOut)
def close_purchase_order(po_id: int, db: DbSession, _: ManagerUser) -> PurchaseOrder:
    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.id == po_id).with_for_update())
    if po is None:
        raise AppError(404, "purchase_order_not_found", f"Purchase order {po_id} does not exist")
    if po.status != "RECEIVED":
        raise AppError(
            409,
            "invalid_transition",
            f"Cannot close a purchase order in status {po.status}",
            {"allowed_from": ["RECEIVED"], "current": po.status},
        )
    po.status = "CLOSED"
    db.flush()
    return get_po_or_404(db, po_id)
