from datetime import date
from decimal import Decimal
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.db.session import get_db
from app.api.deps import require_roles, get_current_user, get_idempotency_key
from app.models.models import PurchaseOrder, PurchaseOrderLine, SalesOrder, SalesOrderLine, Product, Customer, Supplier, Warehouse, Invoice
from app.schemas.schemas import POCreate, POOut, SOCreate, SOOut, InvoiceCreate, InvoiceOut
from app.core.errors import AppError
from app.services.common import audit, paginate, check_idempotency, store_idempotency
from app.services.inventory import add_movement, get_stock

router = APIRouter(tags=["orders"])

def _money(v): return Decimal(str(v))

# Purchase Orders
@router.post("/purchase-orders", response_model=POOut, status_code=201)
def create_po(payload: POCreate, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    if not db.get(Supplier, payload.supplier_id): raise AppError(404, "not_found", "Supplier not found")
    if not db.get(Warehouse, payload.warehouse_id): raise AppError(404, "not_found", "Warehouse not found")
    po = PurchaseOrder(po_number=payload.po_number, supplier_id=payload.supplier_id, warehouse_id=payload.warehouse_id, status="DRAFT", order_date=payload.order_date)
    total = Decimal("0.00")
    for ln in payload.lines:
        if not db.get(Product, ln.product_id): raise AppError(404, "not_found", f"Product {ln.product_id} not found")
        lt = _money(ln.unit_cost) * ln.qty
        total += lt
        po.lines.append(PurchaseOrderLine(product_id=ln.product_id, qty=ln.qty, unit_cost=_money(ln.unit_cost), line_total=lt))
    po.total_amount = total
    db.add(po); db.flush(); audit(db, user.id, "po.create", "purchase_order", po.id)
    return po

@router.post("/purchase-orders/{po_id}/approve", response_model=POOut)
def approve_po(po_id: int, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    po = db.get(PurchaseOrder, po_id)
    if not po: raise AppError(404, "not_found", "PO not found")
    if po.status != "DRAFT": raise AppError(409, "invalid_state", f"Cannot approve PO in {po.status}")
    po.status = "APPROVED"; audit(db, user.id, "po.approve", "purchase_order", po.id); return po

@router.post("/purchase-orders/{po_id}/receive", response_model=POOut)
def receive_po(po_id: int, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    po = db.get(PurchaseOrder, po_id)
    if not po: raise AppError(404, "not_found", "PO not found")
    if po.status != "APPROVED": raise AppError(409, "invalid_state", f"Cannot receive PO in {po.status}")
    for ln in po.lines:
        add_movement(db, warehouse_id=po.warehouse_id, product_id=ln.product_id, qty_delta=ln.qty, reason="PO_RECEIPT", ref_type="PO", ref_id=po.id)
    po.status = "RECEIVED"; audit(db, user.id, "po.receive", "purchase_order", po.id); return po

@router.get("/purchase-orders/{po_id}", response_model=POOut)
def get_po(po_id: int, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    po = db.get(PurchaseOrder, po_id)
    if not po: raise AppError(404, "not_found", "PO not found")
    return po

# Sales Orders
@router.post("/sales-orders", response_model=SOOut, status_code=201)
def create_so(payload: SOCreate, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    if not db.get(Customer, payload.customer_id): raise AppError(404, "not_found", "Customer not found")
    if not db.get(Warehouse, payload.warehouse_id): raise AppError(404, "not_found", "Warehouse not found")
    so = SalesOrder(so_number=payload.so_number, customer_id=payload.customer_id, warehouse_id=payload.warehouse_id, status="DRAFT", order_date=payload.order_date)
    subtotal = tax = Decimal("0.00")
    for ln in payload.lines:
        if not db.get(Product, ln.product_id): raise AppError(404, "not_found", f"Product {ln.product_id} not found")
        line_net = _money(ln.unit_price) * ln.qty
        line_tax = (line_net * _money(ln.tax_rate) / Decimal("100"))
        lt = line_net + line_tax
        subtotal += line_net; tax += line_tax
        so.lines.append(SalesOrderLine(product_id=ln.product_id, qty=ln.qty, unit_price=_money(ln.unit_price), tax_rate=_money(ln.tax_rate), line_total=lt))
    so.subtotal, so.tax_amount, so.total_amount = subtotal, tax, subtotal + tax
    db.add(so); db.flush(); audit(db, user.id, "so.create", "sales_order", so.id); return so

@router.post("/sales-orders/{so_id}/confirm", response_model=SOOut)
def confirm_so(so_id: int, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    so = db.get(SalesOrder, so_id)
    if not so: raise AppError(404, "not_found", "SO not found")
    if so.status != "DRAFT": raise AppError(409, "invalid_state", f"Cannot confirm SO in {so.status}")
    # check stock for all lines first
    for ln in so.lines:
        have = get_stock(db, so.warehouse_id, ln.product_id)
        if have < ln.qty:
            raise AppError(409, "insufficient_stock", f"Product {ln.product_id}: have {have}, need {ln.qty}")
    for ln in so.lines:
        add_movement(db, warehouse_id=so.warehouse_id, product_id=ln.product_id, qty_delta=-ln.qty, reason="SO_ISSUE", ref_type="SO", ref_id=so.id)
    so.status = "CONFIRMED"; audit(db, user.id, "so.confirm", "sales_order", so.id); return so

@router.post("/sales-orders/{so_id}/fulfill", response_model=SOOut)
def fulfill_so(so_id: int, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    so = db.get(SalesOrder, so_id)
    if not so: raise AppError(404, "not_found", "SO not found")
    if so.status == "FULFILLED": return so  # idempotent
    if so.status != "CONFIRMED": raise AppError(409, "invalid_state", f"Cannot fulfill SO in {so.status}")
    so.status = "FULFILLED"; audit(db, user.id, "so.fulfill", "sales_order", so.id); return so

@router.get("/sales-orders/{so_id}", response_model=SOOut)
def get_so(so_id: int, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    so = db.get(SalesOrder, so_id)
    if not so: raise AppError(404, "not_found", "SO not found")
    return so

# Invoices
@router.post("/invoices", response_model=InvoiceOut, status_code=201)
def create_invoice(payload: InvoiceCreate, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER")), idem: str | None = Depends(get_idempotency_key)):
    cached = check_idempotency(db, idem, "POST /invoices", user.id)
    if cached:
        return cached[1]
    so = db.get(SalesOrder, payload.sales_order_id)
    if not so: raise AppError(404, "not_found", "SO not found")
    if so.status not in ("CONFIRMED","FULFILLED"): raise AppError(409, "invalid_state", "SO must be confirmed/fulfilled before invoicing")
    existing = db.execute(select(Invoice).where(Invoice.sales_order_id == so.id)).scalar_one_or_none()
    if existing: raise AppError(409, "conflict", "Invoice already exists for this sales order")
    inv = Invoice(invoice_number=f"INV-{so.so_number}", sales_order_id=so.id, customer_id=so.customer_id, status="OPEN", due_date=payload.due_date, total_amount=so.total_amount, amount_paid=Decimal("0.00"))
    db.add(inv); so.status = "INVOICED"; db.flush(); audit(db, user.id, "invoice.create", "invoice", inv.id)
    body = InvoiceOut.model_validate(inv).model_dump(mode="json")
    store_idempotency(db, idem, "POST /invoices", user.id, 201, body)
    return body
