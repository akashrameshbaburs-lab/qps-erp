from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.deps import CurrentUser, DbSession, StaffUser
from app.errors import AppError
from app.models import Invoice, Payment
from app.pagination import apply_sort, count_rows
from app.schemas import (
    Page,
    PageNum,
    PageSize,
    PaymentCreate,
    PaymentMethod,
    PaymentOut,
    make_page,
)
from app.services.idempotency import execute_idempotent
from app.services.money import money

router = APIRouter(prefix="/payments", tags=["payments"])

SORTABLE = {
    "amount": Payment.amount,
    "paid_at": Payment.paid_at,
    "created_at": Payment.created_at,
    "id": Payment.id,
}


def _payment_stmt():
    return select(Payment).options(joinedload(Payment.invoice))


@router.get("", response_model=Page[PaymentOut])
def list_payments(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    invoice_id: int | None = Query(default=None, gt=0),
    method: PaymentMethod | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str = "-paid_at",
) -> Page[PaymentOut]:
    stmt = _payment_stmt()
    if invoice_id:
        stmt = stmt.where(Payment.invoice_id == invoice_id)
    if method:
        stmt = stmt.where(Payment.method == method)
    if date_from:
        stmt = stmt.where(Payment.paid_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        stmt = stmt.where(Payment.paid_at <= datetime.combine(date_to, datetime.max.time()))
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "-paid_at").order_by(Payment.id.desc())
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([PaymentOut.model_validate(p) for p in rows], total, page, page_size)


@router.post("", response_model=PaymentOut, status_code=201)
def create_payment(
    payload: PaymentCreate,
    db: DbSession,
    user: StaffUser,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> JSONResponse:
    endpoint = "POST /api/v1/payments"
    request_payload = payload.model_dump(mode="json")

    def action() -> Payment:
        invoice = db.scalar(
            select(Invoice).where(Invoice.id == payload.invoice_id).with_for_update()
        )
        if invoice is None:
            raise AppError(404, "invoice_not_found", f"Invoice {payload.invoice_id} does not exist")
        if invoice.status in ("PAID", "VOID"):
            raise AppError(
                409,
                "invoice_not_payable",
                f"Invoice is in status {invoice.status} and cannot accept payments",
                {"current": invoice.status},
            )
        amount = money(payload.amount)
        balance = money(invoice.total - invoice.amount_paid)
        if amount > balance:
            raise AppError(
                409,
                "overpayment",
                "Payment exceeds the outstanding invoice balance",
                {"balance": float(balance), "amount": float(amount)},
            )
        payment = Payment(
            invoice_id=invoice.id,
            invoice=invoice,
            amount=amount,
            method=payload.method,
            reference=payload.reference,
            paid_at=payload.paid_at or datetime.now().astimezone(),
            created_by=user.id,
        )
        invoice.amount_paid = money(invoice.amount_paid + amount)
        invoice.status = "PAID" if invoice.amount_paid >= invoice.total else "PARTIALLY_PAID"
        db.add(payment)
        db.flush()
        loaded = db.scalar(_payment_stmt().where(Payment.id == payment.id))
        assert loaded is not None
        return loaded

    body, replayed = execute_idempotent(
        db,
        key=idempotency_key,
        user=user,
        endpoint=endpoint,
        payload=request_payload,
        action=action,
        serialize=lambda pay: PaymentOut.model_validate(pay).model_dump(mode="json"),
    )
    headers = {"Idempotent-Replay": "true"} if replayed else {}
    return JSONResponse(content=body, status_code=201, headers=headers)


@router.get("/{payment_id}", response_model=PaymentOut)
def get_payment(payment_id: int, db: DbSession, _: CurrentUser) -> Payment:
    payment = db.scalar(_payment_stmt().where(Payment.id == payment_id))
    if payment is None:
        raise AppError(404, "payment_not_found", f"Payment {payment_id} does not exist")
    return payment
