from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import CurrentUser, DbSession, ManagerUser
from app.errors import AppError
from app.models import Product
from app.pagination import apply_sort, count_rows
from app.schemas import (
    MessageOut,
    Page,
    PageNum,
    PageSize,
    ProductCreate,
    ProductOut,
    ProductUpdate,
    make_page,
)
from app.services.money import money

router = APIRouter(prefix="/products", tags=["products"])

SORTABLE = {
    "sku": Product.sku,
    "name": Product.name,
    "category": Product.category,
    "unit_price": Product.unit_price,
    "reorder_level": Product.reorder_level,
    "created_at": Product.created_at,
    "id": Product.id,
}


def get_product_or_404(db: DbSession, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise AppError(404, "product_not_found", f"Product {product_id} does not exist")
    return product


@router.get("", response_model=Page[ProductOut])
def list_products(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    q: str | None = Query(default=None, max_length=160),
    category: str | None = Query(default=None, max_length=60),
    is_active: bool | None = None,
    sort: str = "sku",
) -> Page[ProductOut]:
    stmt = select(Product)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(Product.sku.ilike(pattern) | Product.name.ilike(pattern))
    if category:
        stmt = stmt.where(Product.category == category)
    if is_active is not None:
        stmt = stmt.where(Product.is_active.is_(is_active))
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "sku")
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([ProductOut.model_validate(p) for p in rows], total, page, page_size)


@router.post("", response_model=ProductOut, status_code=201)
def create_product(payload: ProductCreate, db: DbSession, _: ManagerUser) -> Product:
    if db.scalar(select(Product).where(Product.sku == payload.sku)):
        raise AppError(409, "sku_taken", "A product with this SKU already exists")
    product = Product(
        sku=payload.sku,
        name=payload.name,
        category=payload.category,
        unit_price=money(payload.unit_price),
        tax_rate=money(payload.tax_rate),
        reorder_level=payload.reorder_level,
        is_active=payload.is_active,
    )
    db.add(product)
    db.flush()
    return product


@router.get("/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: DbSession, _: CurrentUser) -> Product:
    return get_product_or_404(db, product_id)


@router.patch("/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int, payload: ProductUpdate, db: DbSession, _: ManagerUser
) -> Product:
    product = get_product_or_404(db, product_id)
    data = payload.model_dump(exclude_unset=True)
    for field in ("unit_price", "tax_rate"):
        if field in data and data[field] is not None:
            data[field] = money(data[field])
    for field, value in data.items():
        setattr(product, field, value)
    db.flush()
    return product


@router.delete("/{product_id}", response_model=MessageOut)
def deactivate_product(product_id: int, db: DbSession, _: ManagerUser) -> MessageOut:
    product = get_product_or_404(db, product_id)
    product.is_active = False
    db.flush()
    return MessageOut(message="Product deactivated")
