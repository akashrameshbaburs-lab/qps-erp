from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, asc, desc
from app.db.session import get_db
from app.api.deps import require_roles
from app.models.models import Customer, Supplier, Product, Warehouse, StockMovement
from app.schemas.schemas import CustomerIn, CustomerOut, SupplierIn, SupplierOut, ProductIn, ProductOut, WarehouseIn, WarehouseOut, StockMovementIn, StockMovementOut, PageOut, PageMeta
from app.services.common import paginate, audit
from app.services.inventory import add_movement, get_stock
from app.core.errors import AppError

router = APIRouter(tags=["master"])

def _sort(model, sort: str, allowed: set[str]):
    direction = asc
    name = sort
    if sort.startswith("-"):
        direction = desc
        name = sort[1:]
    if name not in allowed:
        raise AppError(400, "invalid_sort", f"Allowed: {sorted(allowed)}")
    return direction(getattr(model, name))

# Customers
@router.post("/customers", response_model=CustomerOut, status_code=201)
def create_customer(payload: CustomerIn, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    c = Customer(**payload.model_dump())
    db.add(c); db.flush(); audit(db, user.id, "customer.create", "customer", c.id)
    return c

@router.get("/customers", response_model=PageOut)
def list_customers(page: int = 1, page_size: int = 20, sort: str = "id", q: str | None = None, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    stmt = select(Customer)
    if q:
        like = f"%{q}%"
        stmt = stmt.where((Customer.name.ilike(like)) | (Customer.code.ilike(like)))
    stmt = stmt.order_by(_sort(Customer, sort, {"id","name","code","created_at"}))
    items, meta = paginate(stmt, db, page, page_size)
    return PageOut(items=[CustomerOut.model_validate(i).model_dump() for i in items], meta=PageMeta(**meta))

@router.get("/customers/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: int, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    c = db.get(Customer, customer_id)
    if not c: raise AppError(404, "not_found", "Customer not found")
    return c

@router.put("/customers/{customer_id}", response_model=CustomerOut)
def update_customer(customer_id: int, payload: CustomerIn, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    c = db.get(Customer, customer_id)
    if not c: raise AppError(404, "not_found", "Customer not found")
    for k, v in payload.model_dump().items(): setattr(c, k, v)
    audit(db, user.id, "customer.update", "customer", c.id)
    return c

# Suppliers
@router.post("/suppliers", response_model=SupplierOut, status_code=201)
def create_supplier(payload: SupplierIn, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    s = Supplier(**payload.model_dump()); db.add(s); db.flush(); audit(db, user.id, "supplier.create", "supplier", s.id); return s

@router.get("/suppliers", response_model=PageOut)
def list_suppliers(page: int = 1, page_size: int = 20, sort: str = "id", q: str | None = None, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    stmt = select(Supplier)
    if q:
        like = f"%{q}%"
        stmt = stmt.where((Supplier.name.ilike(like)) | (Supplier.code.ilike(like)))
    stmt = stmt.order_by(_sort(Supplier, sort, {"id","name","code","created_at"}))
    items, meta = paginate(stmt, db, page, page_size)
    return PageOut(items=[SupplierOut.model_validate(i).model_dump() for i in items], meta=PageMeta(**meta))

# Products
@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(payload: ProductIn, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    p = Product(**payload.model_dump()); db.add(p); db.flush(); audit(db, user.id, "product.create", "product", p.id); return p

@router.get("/products", response_model=PageOut)
def list_products(page: int = 1, page_size: int = 20, sort: str = "id", category: str | None = None, q: str | None = None, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    stmt = select(Product)
    if category: stmt = stmt.where(Product.category == category)
    if q:
        like = f"%{q}%"; stmt = stmt.where((Product.name.ilike(like)) | (Product.sku.ilike(like)))
    stmt = stmt.order_by(_sort(Product, sort, {"id","name","sku","category","unit_price"}))
    items, meta = paginate(stmt, db, page, page_size)
    return PageOut(items=[ProductOut.model_validate(i).model_dump() for i in items], meta=PageMeta(**meta))

# Warehouses
@router.post("/warehouses", response_model=WarehouseOut, status_code=201)
def create_warehouse(payload: WarehouseIn, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    w = Warehouse(**payload.model_dump()); db.add(w); db.flush(); audit(db, user.id, "warehouse.create", "warehouse", w.id); return w

@router.get("/warehouses", response_model=list[WarehouseOut])
def list_warehouses(db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    return db.execute(select(Warehouse).order_by(Warehouse.id)).scalars().all()

# Stock
@router.post("/stock-movements", response_model=StockMovementOut, status_code=201)
def create_stock_movement(payload: StockMovementIn, db: Session = Depends(get_db), user=Depends(require_roles("ADMIN","MANAGER"))):
    mv = add_movement(db, warehouse_id=payload.warehouse_id, product_id=payload.product_id, qty_delta=payload.qty_delta, reason=payload.reason, ref_type=payload.ref_type, ref_id=payload.ref_id)
    audit(db, user.id, "stock.adjust", "stock_movement", mv.id, f"delta={payload.qty_delta}")
    return mv

@router.get("/stock")
def stock_snapshot(warehouse_id: int, product_id: int, db: Session = Depends(get_db), _=Depends(require_roles("ADMIN","MANAGER","CLERK"))):
    return {"warehouse_id": warehouse_id, "product_id": product_id, "on_hand": get_stock(db, warehouse_id, product_id)}
