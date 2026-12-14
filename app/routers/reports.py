from datetime import date

from fastapi import APIRouter
from sqlalchemy import extract, func, select

from app.deps import CurrentUser, DbSession
from app.models import Customer, Invoice, Product, PurchaseOrder, StockMovement, Supplier
from app.pagination import count_rows
from app.schemas import (
    AgeingRow,
    LowStockRow,
    Page,
    PageNum,
    PageSize,
    SalesByMonthRow,
    SupplierSpendRow,
    TopCustomerRow,
    make_page,
)

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/sales-by-month", response_model=list[SalesByMonthRow])
def sales_by_month(
    db: DbSession,
    _: CurrentUser,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[SalesByMonthRow]:
    year = extract("year", Invoice.issue_date)
    month = extract("month", Invoice.issue_date)
    stmt = (
        select(
            year.label("year"),
            month.label("month"),
            func.sum(Invoice.total).label("revenue"),
            func.count(Invoice.id).label("invoice_count"),
        )
        .where(Invoice.status != "VOID")
        .group_by(year, month)
        .order_by(year, month)
    )
    if date_from:
        stmt = stmt.where(Invoice.issue_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.issue_date <= date_to)
    rows = db.execute(stmt).all()
    return [
        SalesByMonthRow(
            month=f"{int(row.year):04d}-{int(row.month):02d}",
            revenue=float(row.revenue or 0),
            invoices=int(row.invoice_count),
        )
        for row in rows
    ]


@router.get("/top-customers", response_model=Page[TopCustomerRow])
def top_customers(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 10,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[TopCustomerRow]:
    stmt = (
        select(
            Customer.id,
            Customer.code,
            Customer.name,
            func.sum(Invoice.total).label("revenue"),
            func.count(Invoice.id).label("invoice_count"),
        )
        .join(Invoice, Invoice.customer_id == Customer.id)
        .where(Invoice.status != "VOID")
        .group_by(Customer.id, Customer.code, Customer.name)
    )
    if date_from:
        stmt = stmt.where(Invoice.issue_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.issue_date <= date_to)
    total = count_rows(db, stmt)
    rows = db.execute(
        stmt.order_by(func.sum(Invoice.total).desc(), Customer.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        TopCustomerRow(
            customer_id=row[0],
            code=row[1],
            name=row[2],
            revenue=float(row.revenue or 0),
            invoice_count=int(row.invoice_count),
        )
        for row in rows
    ]
    return make_page(items, total, page, page_size)


@router.get("/low-stock", response_model=Page[LowStockRow])
def low_stock(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
) -> Page[LowStockRow]:
    stock_sq = (
        select(
            StockMovement.product_id.label("product_id"),
            func.sum(StockMovement.direction * StockMovement.quantity).label("quantity"),
        )
        .group_by(StockMovement.product_id)
        .subquery()
    )
    quantity = func.coalesce(stock_sq.c.quantity, 0)
    stmt = (
        select(
            Product.id,
            Product.sku,
            Product.name,
            quantity.label("quantity"),
            Product.reorder_level,
        )
        .outerjoin(stock_sq, stock_sq.c.product_id == Product.id)
        .where(Product.is_active.is_(True), quantity < Product.reorder_level)
    )
    total = count_rows(db, stmt)
    rows = db.execute(
        stmt.order_by((Product.reorder_level - quantity).desc(), Product.sku)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        LowStockRow(
            product_id=row[0],
            sku=row[1],
            name=row[2],
            quantity=int(row[3]),
            reorder_level=int(row[4]),
            shortage=int(row[4]) - int(row[3]),
        )
        for row in rows
    ]
    return make_page(items, total, page, page_size)


@router.get("/supplier-spend", response_model=Page[SupplierSpendRow])
def supplier_spend(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[SupplierSpendRow]:
    stmt = (
        select(
            Supplier.id,
            Supplier.code,
            Supplier.name,
            func.sum(PurchaseOrder.total_amount).label("spend"),
            func.count(PurchaseOrder.id).label("po_count"),
        )
        .join(PurchaseOrder, PurchaseOrder.supplier_id == Supplier.id)
        .where(PurchaseOrder.status.in_(["RECEIVED", "CLOSED"]))
        .group_by(Supplier.id, Supplier.code, Supplier.name)
    )
    if date_from:
        stmt = stmt.where(PurchaseOrder.order_date >= date_from)
    if date_to:
        stmt = stmt.where(PurchaseOrder.order_date <= date_to)
    total = count_rows(db, stmt)
    rows = db.execute(
        stmt.order_by(func.sum(PurchaseOrder.total_amount).desc(), Supplier.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        SupplierSpendRow(
            supplier_id=row[0],
            code=row[1],
            name=row[2],
            spend=float(row.spend or 0),
            po_count=int(row.po_count),
        )
        for row in rows
    ]
    return make_page(items, total, page, page_size)


AGEING_BUCKETS = ("current", "1-30", "31-60", "61-90", "90+")


@router.get("/receivables-ageing", response_model=list[AgeingRow])
def receivables_ageing(db: DbSession, _: CurrentUser) -> list[AgeingRow]:
    today = date.today()
    rows = db.execute(
        select(Invoice.due_date, Invoice.total - Invoice.amount_paid).where(
            Invoice.amount_paid < Invoice.total,
            Invoice.status.in_(["ISSUED", "PARTIALLY_PAID"]),
        )
    ).all()
    agg: dict[str, dict[str, float]] = {
        bucket: {"count": 0, "amount": 0.0} for bucket in AGEING_BUCKETS
    }
    for due_date, outstanding in rows:
        days = (today - due_date).days
        if days <= 0:
            bucket = "current"
        elif days <= 30:
            bucket = "1-30"
        elif days <= 60:
            bucket = "31-60"
        elif days <= 90:
            bucket = "61-90"
        else:
            bucket = "90+"
        agg[bucket]["count"] += 1
        agg[bucket]["amount"] += float(outstanding or 0)
    return [
        AgeingRow(
            bucket=bucket,
            invoice_count=int(agg[bucket]["count"]),
            amount=round(agg[bucket]["amount"], 2),
        )
        for bucket in AGEING_BUCKETS
    ]


@router.get("/inventory-value", response_model=dict)
def inventory_value(db: DbSession, _: CurrentUser) -> dict[str, float | int]:
    """Total inventory value at product standard cost, aggregated across warehouses."""
    stock_sq = (
        select(
            StockMovement.product_id.label("product_id"),
            func.sum(StockMovement.direction * StockMovement.quantity).label("quantity"),
        )
        .group_by(StockMovement.product_id)
        .subquery()
    )
    rows = db.execute(
        select(
            func.coalesce(func.sum(stock_sq.c.quantity * Product.unit_price), 0),
            func.coalesce(func.sum(stock_sq.c.quantity), 0),
        ).join(Product, Product.id == stock_sq.c.product_id)
    ).one()
    return {"value": round(float(rows[0] or 0), 2), "units": int(rows[1] or 0)}
