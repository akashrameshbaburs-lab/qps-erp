from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.deps import CurrentUser, DbSession, StaffUser
from app.errors import AppError
from app.models import (
    Customer,
    Invoice,
    InvoiceLine,
    Product,
    SalesOrder,
    SalesOrderLine,
    Warehouse,
)
from app.pagination import apply_sort, count_rows
from app.schemas import (
    InvoiceOut,
    Page,
    PageNum,
    PageSize,
    SalesOrderOut,
    SOCreate,
    SOStatus,
    make_page,
)
from app.services.idempotency import execute_idempotent
from app.services.money import money
from app.services.stock import record_movement, stock_by_product

router = APIRouter(prefix="/sales-orders", tags=["sales-orders"])

SORTABLE = {
    "number": SalesOrder.number,
    "order_date": SalesOrder.order_date,
    "total_amount": SalesOrder.total_amount,
    "created_at": SalesOrder.created_at,
    "id": SalesOrder.id,
}


def _so_stmt():
    return select(SalesOrder).options(
        joinedload(SalesOrder.customer),
        joinedload(SalesOrder.warehouse),
        selectinload(SalesOrder.lines).joinedload(SalesOrderLine.product),
    )


def get_so_or_404(db: DbSession, so_id: int) -> SalesOrder:
    so = db.scalar(_so_stmt().where(SalesOrder.id == so_id))
    if so is None:
        raise AppError(404, "sales_order_not_found", f"Sales order {so_id} does not exist")
    return so


def _invoice_stmt():
    return select(Invoice).options(
        joinedload(Invoice.customer),
        selectinload(Invoice.lines).joinedload(InvoiceLine.product),
    )


def _assign_number(db: DbSession, so: SalesOrder, when: date) -> None:
    so.number = f"TMP-{uuid4().hex}"
    db.flush()
    so.number = f"SO-{when.year}-{so.id:06d}"


@router.get("", response_model=Page[SalesOrderOut])
def list_sales_orders(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    status: SOStatus | None = None,
    customer_id: int | None = Query(default=None, gt=0),
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str = "-order_date",
) -> Page[SalesOrderOut]:
    stmt = _so_stmt()
    if status:
        stmt = stmt.where(SalesOrder.status == status)
    if customer_id:
        stmt = stmt.where(SalesOrder.customer_id == customer_id)
    if date_from:
        stmt = stmt.where(SalesOrder.order_date >= date_from)
    if date_to:
        stmt = stmt.where(SalesOrder.order_date <= date_to)
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "-order_date").order_by(SalesOrder.id.desc())
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([SalesOrderOut.model_validate(so) for so in rows], total, page, page_size)


@router.post("", response_model=SalesOrderOut, status_code=201)
def create_sales_order(payload: SOCreate, db: DbSession, user: StaffUser) -> SalesOrder:
    customer = db.get(Customer, payload.customer_id)
    if customer is None:
        raise AppError(404, "customer_not_found", "Customer does not exist")
    if not customer.is_active:
        raise AppError(409, "customer_inactive", "Customer is inactive")
    warehouse = db.get(Warehouse, payload.warehouse_id)
    if warehouse is None:
        raise AppError(404, "warehouse_not_found", "Warehouse does not exist")
    if not warehouse.is_active:
        raise AppError(409, "warehouse_inactive", "Warehouse is inactive")

    order_date = payload.order_date or date.today()
    so = SalesOrder(
        number=f"TMP-{uuid4().hex}",
        customer_id=customer.id,
        customer=customer,
        warehouse_id=warehouse.id,
        warehouse=warehouse,
        status="DRAFT",
        order_date=order_date,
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
        subtotal = money(Decimal(line.quantity) * product.unit_price)
        tax_amount = money(subtotal * product.tax_rate / Decimal("100"))
        line_total = money(subtotal + tax_amount)
        total += line_total
        so.lines.append(
            SalesOrderLine(
                product_id=product.id,
                product=product,
                quantity=line.quantity,
                unit_price=money(product.unit_price),
                tax_rate=money(product.tax_rate),
                subtotal=subtotal,
                tax_amount=tax_amount,
                line_total=line_total,
            )
        )
    so.total_amount = money(total)
    db.add(so)
    _assign_number(db, so, order_date)
    db.flush()
    return get_so_or_404(db, so.id)


@router.get("/{so_id}", response_model=SalesOrderOut)
def get_sales_order(so_id: int, db: DbSession, _: CurrentUser) -> SalesOrder:
    return get_so_or_404(db, so_id)


@router.post("/{so_id}/confirm", response_model=SalesOrderOut)
def confirm_sales_order(so_id: int, db: DbSession, user: StaffUser) -> SalesOrder:
    so = db.scalar(
        select(SalesOrder)
        .options(selectinload(SalesOrder.lines))
        .where(SalesOrder.id == so_id)
        .with_for_update()
    )
    if so is None:
        raise AppError(404, "sales_order_not_found", f"Sales order {so_id} does not exist")
    if so.status != "DRAFT":
        raise AppError(
            409,
            "invalid_transition",
            f"Cannot confirm a sales order in status {so.status}",
            {"allowed_from": ["DRAFT"], "current": so.status},
        )
    requested: dict[int, int] = {}
    for line in so.lines:
        requested[line.product_id] = requested.get(line.product_id, 0) + line.quantity

    # Lock the product rows so concurrent confirmations serialize on PostgreSQL.
    db.execute(
        select(Product.id).where(Product.id.in_(requested)).with_for_update()
    ).all()
    available = stock_by_product(db, list(requested), so.warehouse_id)
    shortages = [
        {
            "product_id": product_id,
            "requested": qty,
            "available": available.get(product_id, 0),
        }
        for product_id, qty in requested.items()
        if qty > available.get(product_id, 0)
    ]
    if shortages:
        raise AppError(
            409,
            "insufficient_stock",
            "Not enough stock to confirm this sales order",
            {"shortages": shortages},
        )
    for line in so.lines:
        record_movement(
            db,
            product_id=line.product_id,
            warehouse_id=so.warehouse_id,
            movement_type="ISSUE",
            direction=-1,
            quantity=line.quantity,
            reference_type="sales_order",
            reference_id=so.id,
            note=f"Issue for {so.number}",
            created_by=user.id,
        )
    so.status = "CONFIRMED"
    db.flush()
    return get_so_or_404(db, so_id)


@router.post("/{so_id}/fulfill", response_model=SalesOrderOut)
def fulfill_sales_order(so_id: int, db: DbSession, _: StaffUser) -> SalesOrder:
    so = db.scalar(
        select(SalesOrder).where(SalesOrder.id == so_id).with_for_update()
    )
    if so is None:
        raise AppError(404, "sales_order_not_found", f"Sales order {so_id} does not exist")
    if so.status in ("FULFILLED", "INVOICED"):
        return get_so_or_404(db, so_id)
    if so.status != "CONFIRMED":
        raise AppError(
            409,
            "invalid_transition",
            f"Cannot fulfil a sales order in status {so.status}",
            {"allowed_from": ["CONFIRMED"], "current": so.status},
        )
    so.status = "FULFILLED"
    db.flush()
    return get_so_or_404(db, so_id)


@router.post("/{so_id}/invoice", response_model=InvoiceOut, status_code=201)
def invoice_sales_order(
    so_id: int,
    db: DbSession,
    user: StaffUser,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> JSONResponse:
    endpoint = "POST /api/v1/sales-orders/{id}/invoice"
    payload = {"sales_order_id": so_id}

    def action() -> Invoice:
        so = db.scalar(
            select(SalesOrder)
            .options(selectinload(SalesOrder.lines))
            .where(SalesOrder.id == so_id)
            .with_for_update()
        )
        if so is None:
            raise AppError(404, "sales_order_not_found", f"Sales order {so_id} does not exist")
        if so.status == "INVOICED":
            raise AppError(
                409,
                "already_invoiced",
                "This sales order already has an invoice",
            )
        if so.status != "FULFILLED":
            raise AppError(
                409,
                "invalid_transition",
                f"Cannot invoice a sales order in status {so.status}",
                {"allowed_from": ["FULFILLED"], "current": so.status},
            )
        issue_date = date.today()
        invoice = Invoice(
            number=f"TMP-{uuid4().hex}",
            sales_order_id=so.id,
            customer_id=so.customer_id,
            status="ISSUED",
            issue_date=issue_date,
            due_date=issue_date + timedelta(days=30),
            subtotal=Decimal("0.00"),
            tax_total=Decimal("0.00"),
            total=Decimal("0.00"),
            amount_paid=Decimal("0.00"),
        )
        subtotal = Decimal("0.00")
        tax_total = Decimal("0.00")
        for line in so.lines:
            subtotal += money(line.subtotal)
            tax_total += money(line.tax_amount)
            invoice.lines.append(
                InvoiceLine(
                    product_id=line.product_id,
                    quantity=line.quantity,
                    unit_price=money(line.unit_price),
                    tax_rate=money(line.tax_rate),
                    subtotal=money(line.subtotal),
                    tax_amount=money(line.tax_amount),
                    line_total=money(line.line_total),
                )
            )
        invoice.subtotal = money(subtotal)
        invoice.tax_total = money(tax_total)
        invoice.total = money(subtotal + tax_total)
        db.add(invoice)
        db.flush()
        invoice.number = f"INV-{issue_date.year}-{invoice.id:06d}"
        so.status = "INVOICED"
        db.flush()
        loaded = db.scalar(_invoice_stmt().where(Invoice.id == invoice.id))
        assert loaded is not None
        return loaded

    body, replayed = execute_idempotent(
        db,
        key=idempotency_key,
        user=user,
        endpoint=endpoint,
        payload=payload,
        action=action,
        serialize=lambda inv: InvoiceOut.model_validate(inv).model_dump(mode="json"),
    )
    headers = {"Idempotent-Replay": "true"} if replayed else {}
    return JSONResponse(content=body, status_code=201, headers=headers)
