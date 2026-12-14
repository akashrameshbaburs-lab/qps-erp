from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.db.session import get_db
from app.api.deps import require_roles

router = APIRouter(prefix="/reports", tags=["reports"])

@router.get("/sales-by-month")
def sales_by_month(db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER"))):
    dialect = db.bind.dialect.name
    if dialect == "sqlite":
        expr = "strftime('%Y-%m', order_date)"
    else:
        expr = "to_char(order_date, 'YYYY-MM')"
    rows = db.execute(text(f"""
        SELECT {expr} as month, COUNT(*) as orders, SUM(total_amount) as revenue
        FROM sales_orders WHERE status IN ('CONFIRMED','FULFILLED','INVOICED')
        GROUP BY 1 ORDER BY 1
    """)).mappings().all()
    return [{"month": r["month"], "orders": int(r["orders"]), "revenue": float(r["revenue"] or 0)} for r in rows]

@router.get("/top-customers")
def top_customers(limit: int = 10, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER"))):
    rows = db.execute(text("""
        SELECT c.id, c.code, c.name, COUNT(so.id) as orders, SUM(so.total_amount) as revenue
        FROM customers c JOIN sales_orders so ON so.customer_id = c.id
        WHERE so.status IN ('CONFIRMED','FULFILLED','INVOICED')
        GROUP BY c.id, c.code, c.name
        ORDER BY revenue DESC LIMIT :limit
    """), {"limit": limit}).mappings().all()
    return [{"customer_id": r["id"], "code": r["code"], "name": r["name"], "orders": int(r["orders"]), "revenue": float(r["revenue"] or 0)} for r in rows]

@router.get("/low-stock")
def low_stock(db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    rows = db.execute(text("""
        SELECT p.id, p.sku, p.name, p.reorder_level, COALESCE(SUM(sm.qty_delta),0) as on_hand
        FROM products p LEFT JOIN stock_movements sm ON sm.product_id = p.id
        GROUP BY p.id, p.sku, p.name, p.reorder_level
        HAVING COALESCE(SUM(sm.qty_delta),0) <= p.reorder_level
        ORDER BY on_hand ASC
    """)).mappings().all()
    return [{"product_id": r["id"], "sku": r["sku"], "name": r["name"], "reorder_level": int(r["reorder_level"]), "on_hand": int(r["on_hand"])} for r in rows]

@router.get("/supplier-spend")
def supplier_spend(db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER"))):
    rows = db.execute(text("""
        SELECT s.id, s.code, s.name, COUNT(po.id) as pos, SUM(po.total_amount) as spend
        FROM suppliers s JOIN purchase_orders po ON po.supplier_id = s.id
        WHERE po.status IN ('APPROVED','RECEIVED','CLOSED')
        GROUP BY s.id, s.code, s.name ORDER BY spend DESC
    """)).mappings().all()
    return [{"supplier_id": r["id"], "code": r["code"], "name": r["name"], "purchase_orders": int(r["pos"]), "spend": float(r["spend"] or 0)} for r in rows]

@router.get("/receivables")
def receivables(db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER"))):
    rows = db.execute(text("""
        SELECT i.id, i.invoice_number, c.name as customer, i.total_amount, i.amount_paid,
               (i.total_amount - i.amount_paid) as outstanding, i.due_date, i.status
        FROM invoices i JOIN customers c ON c.id = i.customer_id
        WHERE i.status IN ('OPEN','PARTIAL')
        ORDER BY i.due_date ASC
    """)).mappings().all()
    return [{"invoice_id": r["id"], "invoice_number": r["invoice_number"], "customer": r["customer"], "total": float(r["total_amount"]), "paid": float(r["amount_paid"]), "outstanding": float(r["outstanding"]), "due_date": str(r["due_date"]), "status": r["status"]} for r in rows]
