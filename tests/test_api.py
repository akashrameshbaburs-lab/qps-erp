from datetime import date, timedelta
from decimal import Decimal

def seed_master(client, h):
    # warehouse
    r = client.post("/api/v1/warehouses", json={"code":"WH1","name":"Main","location":"Chennai"}, headers=h)
    assert r.status_code == 201
    wh = r.json()["id"]
    # supplier
    r = client.post("/api/v1/suppliers", json={"code":"SUP1","name":"Acme","email":"sup1@example.com","payment_terms_days":30}, headers=h)
    assert r.status_code == 201
    sup = r.json()["id"]
    # customer
    r = client.post("/api/v1/customers", json={"code":"C1","name":"Cust One","email":"c1@example.com","phone":"9","credit_limit":"10000"}, headers=h)
    assert r.status_code == 201
    cust = r.json()["id"]
    # product
    r = client.post("/api/v1/products", json={"sku":"SKU1","name":"Widget","category":"Gadgets","unit_price":"100.00","tax_rate":"18.00","reorder_level":5}, headers=h)
    assert r.status_code == 201
    prod = r.json()["id"]
    return wh, sup, cust, prod

def receive_stock(client, h, wh, prod, qty=50):
    r = client.post("/api/v1/stock-movements", json={"warehouse_id":wh,"product_id":prod,"qty_delta":qty,"reason":"ADJUSTMENT","ref_type":"SEED"}, headers=h)
    assert r.status_code == 201, r.text


def test_health(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

def test_ready(client):
    r = client.get("/healthz/ready")
    assert r.status_code == 200
    assert r.json()["db"] == "ok"

def test_auth_me(client, admin_headers):
    r = client.get("/api/v1/auth/me", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["role"] == "ADMIN"

def test_login_invalid(client, db):
    r = client.post("/api/v1/auth/login", json={"email":"nobody@example.com","password":"x"})
    assert r.status_code == 401
    body = r.json()
    assert body["error"]["code"] == "invalid_credentials"
    assert "request_id" in body

def test_rbac_clerk_cannot_create_user(client, clerk_headers):
    r = client.post("/api/v1/auth/register", json={"email":"x@example.com","full_name":"X","password":"Pass@12345","role":"CLERK"}, headers=clerk_headers)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "forbidden"

def test_admin_can_register_user(client, admin_headers):
    r = client.post("/api/v1/auth/register", json={"email":"new@example.com","full_name":"New User","password":"Pass@12345","role":"CLERK"}, headers=admin_headers)
    assert r.status_code == 201
    assert r.json()["email"] == "new@example.com"

def test_create_and_list_customers(client, admin_headers):
    seed_master(client, admin_headers)
    r = client.get("/api/v1/customers?page=1&page_size=10", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["meta"]["total"] == 1
    assert body["items"][0]["code"] == "C1"

def test_customer_pagination_bounds(client, admin_headers):
    for i in range(5):
        client.post("/api/v1/customers", json={"code":f"C{i}","name":f"Cust {i}","email":f"c{i}@ex.com","phone":"1","credit_limit":"0"}, headers=admin_headers)
    r = client.get("/api/v1/customers?page=2&page_size=2", headers=admin_headers)
    assert r.status_code == 200
    b = r.json()
    assert b["meta"]["page"] == 2
    assert b["meta"]["page_size"] == 2
    assert len(b["items"]) == 2

def test_invalid_sort_rejected(client, admin_headers):
    r = client.get("/api/v1/customers?sort=hack", headers=admin_headers)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_sort"

def test_create_product_and_list_filter(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    r = client.get("/api/v1/products?category=Gadgets", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["meta"]["total"] == 1

def test_stock_adjustment_and_snapshot(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 25)
    r = client.get(f"/api/v1/stock?warehouse_id={wh}&product_id={prod}", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["on_hand"] == 25

def test_stock_insufficient_issue(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 5)
    r = client.post("/api/v1/stock-movements", json={"warehouse_id":wh,"product_id":prod,"qty_delta":-10,"reason":"ADJUSTMENT","ref_type":"MANUAL"}, headers=admin_headers)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "insufficient_stock"

def test_po_lifecycle_receive_updates_stock(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    po = {"po_number":"PO-1","supplier_id":sup,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":10,"unit_cost":"80.00"}]}
    r = client.post("/api/v1/purchase-orders", json=po, headers=admin_headers)
    assert r.status_code == 201
    po_id = r.json()["id"]
    r = client.post(f"/api/v1/purchase-orders/{po_id}/approve", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "APPROVED"
    r = client.post(f"/api/v1/purchase-orders/{po_id}/receive", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "RECEIVED"
    snap = client.get(f"/api/v1/stock?warehouse_id={wh}&product_id={prod}", headers=admin_headers).json()
    assert snap["on_hand"] == 10

def test_po_receive_wrong_state(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    po = {"po_number":"PO-2","supplier_id":sup,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_cost":"1.00"}]}
    po_id = client.post("/api/v1/purchase-orders", json=po, headers=admin_headers).json()["id"]
    r = client.post(f"/api/v1/purchase-orders/{po_id}/receive", headers=admin_headers)
    assert r.status_code == 409

def test_so_confirm_fulfill_and_invoice(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 20)
    so = {"so_number":"SO-1","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":2,"unit_price":"100.00","tax_rate":"18.00"}]}
    r = client.post("/api/v1/sales-orders", json=so, headers=admin_headers)
    assert r.status_code == 201
    so_id = r.json()["id"]
    assert Decimal(r.json()["total_amount"]) == Decimal("236.00")
    r = client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "CONFIRMED"
    # stock decreased
    snap = client.get(f"/api/v1/stock?warehouse_id={wh}&product_id={prod}", headers=admin_headers).json()
    assert snap["on_hand"] == 18
    # fulfill idempotent
    r1 = client.post(f"/api/v1/sales-orders/{so_id}/fulfill", headers=admin_headers)
    r2 = client.post(f"/api/v1/sales-orders/{so_id}/fulfill", headers=admin_headers)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["status"] == "FULFILLED"
    # invoice
    inv = client.post("/api/v1/invoices", json={"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}, headers=admin_headers)
    assert inv.status_code == 201
    assert inv.json()["status"] == "OPEN"
    assert Decimal(inv.json()["total_amount"]) == Decimal("236.00")

def test_so_confirm_insufficient_stock(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 1)
    so = {"so_number":"SO-2","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":5,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    r = client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "insufficient_stock"

def test_invoice_duplicate_blocked(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-3","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    payload = {"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}
    r1 = client.post("/api/v1/invoices", json=payload, headers=admin_headers)
    r2 = client.post("/api/v1/invoices", json=payload, headers=admin_headers)
    assert r1.status_code == 201
    assert r2.status_code == 409

def test_payment_partial_then_paid(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-4","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    inv = client.post("/api/v1/invoices", json={"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}, headers=admin_headers).json()
    inv_id = inv["id"]
    r = client.post("/api/v1/payments", json={"invoice_id":inv_id,"amount":"40.00","method":"BANK","reference":"p1"}, headers=admin_headers)
    assert r.status_code == 201
    inv2 = client.get(f"/api/v1/invoices/{inv_id}", headers=admin_headers).json()["invoice"]
    assert inv2["status"] == "PARTIAL"
    r = client.post("/api/v1/payments", json={"invoice_id":inv_id,"amount":"60.00","method":"BANK","reference":"p2"}, headers=admin_headers)
    assert r.status_code == 201
    inv3 = client.get(f"/api/v1/invoices/{inv_id}", headers=admin_headers).json()["invoice"]
    assert inv3["status"] == "PAID"

def test_overpayment_rejected(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-5","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    inv = client.post("/api/v1/invoices", json={"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}, headers=admin_headers).json()
    r = client.post("/api/v1/payments", json={"invoice_id":inv["id"],"amount":"150.00","method":"CASH","reference":"x"}, headers=admin_headers)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "overpayment"

def test_idempotent_invoice(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-6","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    payload = {"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}
    h = {**admin_headers, "Idempotency-Key": "idem-inv-1"}
    r1 = client.post("/api/v1/invoices", json=payload, headers=h)
    r2 = client.post("/api/v1/invoices", json=payload, headers=h)
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]
    assert r1.json()["invoice_number"] == r2.json()["invoice_number"]

def test_idempotent_payment(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-7","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    inv = client.post("/api/v1/invoices", json={"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}, headers=admin_headers).json()
    h = {**admin_headers, "Idempotency-Key": "idem-pay-1"}
    p = {"invoice_id":inv["id"],"amount":"50.00","method":"CASH","reference":"a"}
    r1 = client.post("/api/v1/payments", json=p, headers=h)
    r2 = client.post("/api/v1/payments", json=p, headers=h)
    assert r1.json()["id"] == r2.json()["id"]
    inv2 = client.get(f"/api/v1/invoices/{inv['id']}", headers=admin_headers).json()["invoice"]
    assert Decimal(inv2["amount_paid"]) == Decimal("50.00")

def test_reports_sales_and_low_stock(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-8","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    r = client.get("/api/v1/reports/sales-by-month", headers=admin_headers)
    assert r.status_code == 200
    assert len(r.json()) >= 1
    r = client.get("/api/v1/reports/top-customers", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()[0]["name"] == "Cust One"
    r = client.get("/api/v1/reports/low-stock", headers=admin_headers)
    assert r.status_code == 200

def test_reports_supplier_spend_and_receivables(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    # PO
    po = {"po_number":"PO-R1","supplier_id":sup,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":5,"unit_cost":"10.00"}]}
    po_id = client.post("/api/v1/purchase-orders", json=po, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/approve", headers=admin_headers)
    r = client.get("/api/v1/reports/supplier-spend", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()[0]["spend"] == 50.0
    # receivable
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-R1","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"100.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    client.post("/api/v1/invoices", json={"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}, headers=admin_headers)
    r = client.get("/api/v1/reports/receivables", headers=admin_headers)
    assert r.status_code == 200
    assert len(r.json()) == 1
    assert r.json()[0]["outstanding"] == 100.0

def test_validation_error_envelope(client, admin_headers):
    r = client.post("/api/v1/customers", json={"code":"X"}, headers=admin_headers)
    assert r.status_code == 422
    body = r.json()
    assert body["error"]["code"] == "validation_error"
    assert "request_id" in body

def test_unauthorized_envelope(client):
    r = client.get("/api/v1/customers")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"

def test_po_not_found(client, admin_headers):
    r = client.get("/api/v1/purchase-orders/9999", headers=admin_headers)
    assert r.status_code == 404

def test_so_not_found(client, admin_headers):
    r = client.get("/api/v1/sales-orders/9999", headers=admin_headers)
    assert r.status_code == 404

def test_receive_po_idempotent_state_guard(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    po = {"po_number":"PO-3","supplier_id":sup,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":2,"unit_cost":"10.00"}]}
    po_id = client.post("/api/v1/purchase-orders", json=po, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/approve", headers=admin_headers)
    client.post(f"/api/v1/purchase-orders/{po_id}/receive", headers=admin_headers)
    r = client.post(f"/api/v1/purchase-orders/{po_id}/receive", headers=admin_headers)
    assert r.status_code == 409

def test_customer_get_and_update(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    r = client.get(f"/api/v1/customers/{cust}", headers=admin_headers)
    assert r.status_code == 200
    payload = {"code":"C1","name":"Cust One Updated","email":"c1@example.com","phone":"9","credit_limit":"20000","is_active":True}
    r = client.put(f"/api/v1/customers/{cust}", json=payload, headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["name"] == "Cust One Updated"

def test_list_suppliers(client, admin_headers):
    seed_master(client, admin_headers)
    r = client.get("/api/v1/suppliers", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["meta"]["total"] == 1

def test_list_warehouses(client, admin_headers):
    seed_master(client, admin_headers)
    r = client.get("/api/v1/warehouses", headers=admin_headers)
    assert r.status_code == 200
    assert len(r.json()) == 1

def test_invoice_requires_confirmed_so(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    so = {"so_number":"SO-D","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"10.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    r = client.post("/api/v1/invoices", json={"sales_order_id": so_id, "due_date": str(date.today()+timedelta(days=30))}, headers=admin_headers)
    assert r.status_code == 409

def test_payment_invoice_not_found(client, admin_headers):
    r = client.post("/api/v1/payments", json={"invoice_id":9999,"amount":"10.00","method":"CASH","reference":""}, headers=admin_headers)
    assert r.status_code == 404

def test_create_so_invalid_customer(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    so = {"so_number":"SO-X","customer_id":9999,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"10.00","tax_rate":"0"}]}
    r = client.post("/api/v1/sales-orders", json=so, headers=admin_headers)
    assert r.status_code == 404

def test_create_po_invalid_supplier(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    po = {"po_number":"PO-X","supplier_id":9999,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_cost":"1.00"}]}
    r = client.post("/api/v1/purchase-orders", json=po, headers=admin_headers)
    assert r.status_code == 404

def test_confirm_so_wrong_state(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    receive_stock(client, admin_headers, wh, prod, 10)
    so = {"so_number":"SO-C","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"10.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    r = client.post(f"/api/v1/sales-orders/{so_id}/confirm", headers=admin_headers)
    assert r.status_code == 409

def test_fulfill_requires_confirmed(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    so = {"so_number":"SO-F","customer_id":cust,"warehouse_id":wh,"order_date":str(date.today()),"lines":[{"product_id":prod,"qty":1,"unit_price":"10.00","tax_rate":"0"}]}
    so_id = client.post("/api/v1/sales-orders", json=so, headers=admin_headers).json()["id"]
    r = client.post(f"/api/v1/sales-orders/{so_id}/fulfill", headers=admin_headers)
    assert r.status_code == 409

def test_reports_require_manager(client, clerk_headers):
    r = client.get("/api/v1/reports/sales-by-month", headers=clerk_headers)
    assert r.status_code == 403

def test_clerk_cannot_create_product(client, clerk_headers):
    r = client.post("/api/v1/products", json={"sku":"S","name":"N","category":"Cat","unit_price":"1","tax_rate":"0","reorder_level":0}, headers=clerk_headers)
    assert r.status_code == 403

def test_stock_negative_guard_on_manual_adjust(client, admin_headers):
    wh, sup, cust, prod = seed_master(client, admin_headers)
    r = client.post("/api/v1/stock-movements", json={"warehouse_id":wh,"product_id":prod,"qty_delta":-1,"reason":"ADJUSTMENT","ref_type":"MANUAL"}, headers=admin_headers)
    assert r.status_code == 409

def test_get_po_not_found(client, admin_headers):
    r = client.get("/api/v1/purchase-orders/99999", headers=admin_headers)
    assert r.status_code == 404

def test_products_pagination(client, admin_headers):
    for i in range(3):
        client.post("/api/v1/products", json={"sku":f"SKUP{i:03d}","name":f"P{i}","category":"Cat","unit_price":"10.00","tax_rate":"0","reorder_level":0}, headers=admin_headers)
    r = client.get("/api/v1/products?page=1&page_size=2", headers=admin_headers)
    assert r.status_code == 200
    assert len(r.json()["items"]) == 2




