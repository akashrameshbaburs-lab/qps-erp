"""Seed demo data for QPS ERP (run against DATABASE_URL)."""
import os, random
from datetime import date, timedelta
from decimal import Decimal
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app.db.session import SessionLocal, engine
from app.db.base import Base
from app.core.security import hash_password
from app.models.models import User, Customer, Supplier, Product, Warehouse, StockMovement, PurchaseOrder, PurchaseOrderLine, SalesOrder, SalesOrderLine, Invoice, Payment

random.seed(42)

def run():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.query(User).count() > 0:
            print("seed: already populated")
            return
        # users
        users = [
            User(email="admin@qps.example.com", full_name="Admin User", password_hash=hash_password("Admin@12345"), role="ADMIN"),
            User(email="manager@qps.example.com", full_name="Manager User", password_hash=hash_password("Manager@12345"), role="MANAGER"),
            User(email="clerk@qps.example.com", full_name="Clerk User", password_hash=hash_password("Clerk@12345"), role="CLERK"),
        ]
        db.add_all(users); db.flush()

        whs = [Warehouse(code="WH-CHN", name="Chennai Central", location="Chennai"),
               Warehouse(code="WH-BLR", name="Bangalore Hub", location="Bangalore"),
               Warehouse(code="WH-MUM", name="Mumbai Hub", location="Mumbai")]
        db.add_all(whs); db.flush()

        customers = []
        for i in range(1, 61):
            customers.append(Customer(code=f"CUST-{i:03d}", name=f"Customer {i}", email=f"customer{i}@example.com", phone=f"900000{i:04d}", credit_limit=Decimal(str(50000 + i*1000))))
        db.add_all(customers); db.flush()

        suppliers = []
        for i in range(1, 26):
            suppliers.append(Supplier(code=f"SUP-{i:03d}", name=f"Supplier {i}", email=f"supplier{i}@example.com", payment_terms_days=30))
        db.add_all(suppliers); db.flush()

        categories = ["Electronics","Mechanical","Packaging","Office","Raw Material"]
        products = []
        for i in range(1, 121):
            products.append(Product(sku=f"SKU-{i:04d}", name=f"Product {i}", category=categories[i % len(categories)], unit_price=Decimal(str(100 + i*5)), tax_rate=Decimal("18.00"), reorder_level=10))
        db.add_all(products); db.flush()

        # initial stock
        for p in products:
            for w in whs:
                db.add(StockMovement(warehouse_id=w.id, product_id=p.id, qty_delta=200, reason="ADJUSTMENT", ref_type="SEED"))

        # purchase orders
        for i in range(1, 121):
            sup = suppliers[(i-1) % len(suppliers)]
            wh = whs[(i-1) % len(whs)]
            po = PurchaseOrder(po_number=f"PO-{i:05d}", supplier_id=sup.id, warehouse_id=wh.id, status="RECEIVED", order_date=date(2025,1,1) + timedelta(days=i))
            total = Decimal("0")
            for j in range(2):
                prod = products[(i+j) % len(products)]
                qty = 10 + (i % 20)
                cost = prod.unit_price * Decimal("0.8")
                lt = cost * qty
                total += lt
                po.lines.append(PurchaseOrderLine(product_id=prod.id, qty=qty, unit_cost=cost, line_total=lt))
                db.add(StockMovement(warehouse_id=wh.id, product_id=prod.id, qty_delta=qty, reason="PO_RECEIPT", ref_type="PO", ref_id=i))
            po.total_amount = total
            db.add(po)
        db.flush()

        # sales orders + invoices + payments
        invoice_count = 0
        for i in range(1, 301):
            cust = customers[(i-1) % len(customers)]
            wh = whs[(i-1) % len(whs)]
            so = SalesOrder(so_number=f"SO-{i:05d}", customer_id=cust.id, warehouse_id=wh.id, status="DRAFT", order_date=date(2025,1,1) + timedelta(days=i % 300))
            subtotal = tax = Decimal("0")
            for j in range(2):
                prod = products[(i*2+j) % len(products)]
                qty = 1 + (i % 5)
                net = prod.unit_price * qty
                line_tax = net * Decimal("0.18")
                subtotal += net; tax += line_tax
                so.lines.append(SalesOrderLine(product_id=prod.id, qty=qty, unit_price=prod.unit_price, tax_rate=Decimal("18.00"), line_total=net+line_tax))
            so.subtotal, so.tax_amount, so.total_amount = subtotal, tax, subtotal+tax
            so.status = "CONFIRMED"
            db.add(so); db.flush()
            # stock issue
            for ln in so.lines:
                db.add(StockMovement(warehouse_id=wh.id, product_id=ln.product_id, qty_delta=-ln.qty, reason="SO_ISSUE", ref_type="SO", ref_id=so.id))
            # invoice ~80%
            if i % 5 != 0:
                invoice_count += 1
                inv = Invoice(invoice_number=f"INV-SO-{i:05d}", sales_order_id=so.id, customer_id=cust.id, status="OPEN", due_date=so.order_date + timedelta(days=30), total_amount=so.total_amount, amount_paid=Decimal("0.00"))
                db.add(inv); db.flush()
                so.status = "INVOICED"
                # pay ~70% of invoices
                if i % 10 not in (0,1,2):
                    amt = so.total_amount if i % 4 != 0 else (so.total_amount / Decimal("2"))
                    db.add(Payment(invoice_id=inv.id, amount=amt, method="BANK", reference=f"PAY-{i:05d}"))
                    inv.amount_paid = amt
                    inv.status = "PAID" if amt >= so.total_amount else "PARTIAL"
        db.commit()
        counts = {t.__tablename__: db.query(t).count() for t in [User,Customer,Supplier,Product,Warehouse,StockMovement,PurchaseOrder,PurchaseOrderLine,SalesOrder,SalesOrderLine,Invoice,Payment]}
        total = sum(counts.values())
        print("seed: ok total_rows=", total)
        for k,v in counts.items(): print(" ", k, v)
    finally:
        db.close()

if __name__ == "__main__":
    run()
