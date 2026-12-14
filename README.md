# QPS ERP

Production-grade ERP-style backend for quotation/purchase/sales/order-to-cash workflows, built with FastAPI + SQLAlchemy + PostgreSQL.

## What it covers
- **Auth & RBAC**: JWT bearer auth, roles (`ADMIN`, `MANAGER`, `CLERK`) enforced per endpoint.
- **Master data**: customers, suppliers, products, warehouses with pagination, filtering, sorting.
- **Inventory**: immutable stock movement ledger; on-hand derived by query; negative-stock guard.
- **Procurement**: purchase order lifecycle `DRAFT -> APPROVED -> RECEIVED` with atomic stock receipt.
- **Sales / order-to-cash**: sales order `DRAFT -> CONFIRMED -> FULFILLED -> INVOICED`, stock issue on confirm, invoice generation, partial/full payments.
- **Controls**: idempotency keys for invoice/payment creation, request IDs, structured JSON logs, rate limiting, consistent error envelope, health/readiness probes.
- **Data model**: normalized relational schema (users, customers, suppliers, products, warehouses, stock_movements, purchase_orders/lines, sales_orders/lines, invoices, payments, audit_logs, idempotency_keys) with constraints and indexes.

## Architecture
- `app/api` - routers and dependencies (auth/RBAC/idempotency)
- `app/services` - inventory and shared domain helpers
- `app/models` - SQLAlchemy 2.0 ORM models
- `app/schemas` - Pydantic v2 request/response schemas
- `app/core` - config, security, logging, rate limit, errors
- `scripts/seed.py` - deterministic demo dataset (5000+ rows)
- `tests/` - API/service tests (pytest)

## API surface (v1)
- `POST /api/v1/auth/login`, `POST /api/v1/auth/register` (admin), `GET /api/v1/auth/me`
- CRUD/list: `/customers`, `/suppliers`, `/products`, `/warehouses`
- Inventory: `POST /stock-movements`, `GET /stock?warehouse_id=&product_id=`
- Procurement: `POST/GET /purchase-orders`, `/purchase-orders/{id}/approve`, `/purchase-orders/{id}/receive`
- Sales: `POST/GET /sales-orders`, `/sales-orders/{id}/confirm`, `/sales-orders/{id}/fulfill`
- Billing: `POST /invoices` (idempotent), `GET /invoices/{id}`, `POST /payments` (idempotent)
- Reports: `/reports/sales-by-month`, `/reports/top-customers`, `/reports/low-stock`, `/reports/supplier-spend`, `/reports/receivables`
- Ops: `GET /healthz`, `GET /healthz/ready`

## Run locally (SQLite quickstart)
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env  # set SECRET_KEY
uvicorn app.main:app --reload
# seed demo data
python scripts/seed.py
```

## Run with Docker (PostgreSQL)
```bash
docker compose up --build
# API: http://localhost:8000/docs
```

## Tests
```bash
pytest -q
```

## Quality gates / production notes
- Passwords hashed with `scrypt`; JWT access tokens; role checks on mutating/report endpoints.
- Idempotency-Key supported on `POST /invoices` and `POST /payments` to prevent duplicate side effects on retries.
- Stock issues are transactional and guarded against negative on-hand.
- `/healthz/ready` verifies DB connectivity; requests carry `X-Request-ID` and JSON structured logs.
- Alembic configured for migrations (`alembic/`); models are the source of truth.

## Demo credentials (seed)
- admin@qps.example.com / Admin@12345
- manager@qps.example.com / Manager@12345
- clerk@qps.example.com / Clerk@12345
