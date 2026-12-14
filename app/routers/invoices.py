from datetime import date

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.deps import CurrentUser, DbSession
from app.errors import AppError
from app.models import Invoice, InvoiceLine, Payment
from app.pagination import apply_sort, count_rows
from app.schemas import (
    InvoiceOut,
    InvoiceStatus,
    Page,
    PageNum,
    PageSize,
    PaymentOut,
    make_page,
)

router = APIRouter(prefix="/invoices", tags=["invoices"])

SORTABLE = {
    "number": Invoice.number,
    "issue_date": Invoice.issue_date,
    "due_date": Invoice.due_date,
    "total": Invoice.total,
    "amount_paid": Invoice.amount_paid,
    "created_at": Invoice.created_at,
    "id": Invoice.id,
}


def _invoice_stmt():
    return select(Invoice).options(
        joinedload(Invoice.customer),
        selectinload(Invoice.lines).joinedload(InvoiceLine.product),
    )


def get_invoice_or_404(db: DbSession, invoice_id: int) -> Invoice:
    invoice = db.scalar(_invoice_stmt().where(Invoice.id == invoice_id))
    if invoice is None:
        raise AppError(404, "invoice_not_found", f"Invoice {invoice_id} does not exist")
    return invoice


@router.get("", response_model=Page[InvoiceOut])
def list_invoices(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    status: InvoiceStatus | None = None,
    customer_id: int | None = Query(default=None, gt=0),
    overdue: bool = False,
    sort: str = "-issue_date",
) -> Page[InvoiceOut]:
    stmt = _invoice_stmt()
    if status:
        stmt = stmt.where(Invoice.status == status)
    if customer_id:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    if overdue:
        stmt = stmt.where(Invoice.due_date < date.today(), Invoice.amount_paid < Invoice.total)
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "-issue_date").order_by(Invoice.id.desc())
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([InvoiceOut.model_validate(inv) for inv in rows], total, page, page_size)


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: int, db: DbSession, _: CurrentUser) -> Invoice:
    return get_invoice_or_404(db, invoice_id)


@router.get("/{invoice_id}/payments", response_model=Page[PaymentOut])
def list_invoice_payments(
    invoice_id: int,
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
) -> Page[PaymentOut]:
    get_invoice_or_404(db, invoice_id)
    stmt = (
        select(Payment)
        .options(joinedload(Payment.invoice))
        .where(Payment.invoice_id == invoice_id)
        .order_by(Payment.paid_at.desc(), Payment.id.desc())
    )
    total = count_rows(db, stmt)
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([PaymentOut.model_validate(p) for p in rows], total, page, page_size)
