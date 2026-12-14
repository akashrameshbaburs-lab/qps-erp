from decimal import Decimal
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.api.deps import require_roles, get_idempotency_key
from app.models.models import Invoice, Payment
from app.schemas.schemas import PaymentIn, PaymentOut
from app.core.errors import AppError
from app.services.common import audit, check_idempotency, store_idempotency

router = APIRouter(tags=["payments"])

@router.post("/payments", response_model=PaymentOut, status_code=201)
def create_payment(payload: PaymentIn, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER")), idem: str | None = Depends(get_idempotency_key)):
    cached = check_idempotency(db, idem, "POST /payments", user.id)
    if cached:
        return cached[1]
    inv = db.get(Invoice, payload.invoice_id)
    if not inv: raise AppError(404, "not_found", "Invoice not found")
    if inv.status in ("PAID", "VOID"): raise AppError(409, "invalid_state", f"Invoice is {inv.status}")
    remaining = Decimal(str(inv.total_amount)) - Decimal(str(inv.amount_paid))
    amt = Decimal(str(payload.amount))
    if amt > remaining:
        raise AppError(409, "overpayment", f"Payment {amt} exceeds remaining balance {remaining}")
    pay = Payment(invoice_id=inv.id, amount=amt, method=payload.method, reference=payload.reference)
    inv.amount_paid = Decimal(str(inv.amount_paid)) + amt
    inv.status = "PAID" if inv.amount_paid >= inv.total_amount else "PARTIAL"
    db.add(pay); db.flush(); audit(db, user.id, "payment.create", "payment", pay.id, f"invoice={inv.id}")
    body = PaymentOut.model_validate(pay).model_dump(mode="json")
    store_idempotency(db, idem, "POST /payments", user.id, 201, body)
    return body

@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: int, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    inv = db.get(Invoice, invoice_id)
    if not inv: raise AppError(404, "not_found", "Invoice not found")
    pays = db.query(Payment).filter(Payment.invoice_id == inv.id).all()
    return {"invoice": {"id": inv.id, "invoice_number": inv.invoice_number, "sales_order_id": inv.sales_order_id, "status": inv.status, "total_amount": str(inv.total_amount), "amount_paid": str(inv.amount_paid), "due_date": str(inv.due_date)}, "payments": [{"id": p.id, "amount": str(p.amount), "method": p.method, "reference": p.reference} for p in pays]}
