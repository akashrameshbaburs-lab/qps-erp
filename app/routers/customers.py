from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import CurrentUser, DbSession, ManagerUser
from app.errors import AppError
from app.models import Customer
from app.pagination import apply_sort, count_rows
from app.schemas import (
    CustomerCreate,
    CustomerOut,
    CustomerUpdate,
    MessageOut,
    Page,
    PageNum,
    PageSize,
    make_page,
)
from app.services.money import money

router = APIRouter(prefix="/customers", tags=["customers"])

SORTABLE = {
    "code": Customer.code,
    "name": Customer.name,
    "credit_limit": Customer.credit_limit,
    "created_at": Customer.created_at,
    "id": Customer.id,
}


def get_customer_or_404(db: DbSession, customer_id: int) -> Customer:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise AppError(404, "customer_not_found", f"Customer {customer_id} does not exist")
    return customer


@router.get("", response_model=Page[CustomerOut])
def list_customers(
    db: DbSession,
    _: CurrentUser,
    page: PageNum = 1,
    page_size: PageSize = 20,
    q: str | None = Query(default=None, max_length=160),
    is_active: bool | None = None,
    sort: str = "code",
) -> Page[CustomerOut]:
    stmt = select(Customer)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            Customer.code.ilike(pattern)
            | Customer.name.ilike(pattern)
            | Customer.email.ilike(pattern)
        )
    if is_active is not None:
        stmt = stmt.where(Customer.is_active.is_(is_active))
    total = count_rows(db, stmt)
    stmt = apply_sort(stmt, sort, SORTABLE, "code")
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return make_page([CustomerOut.model_validate(c) for c in rows], total, page, page_size)


@router.post("", response_model=CustomerOut, status_code=201)
def create_customer(payload: CustomerCreate, db: DbSession, _: ManagerUser) -> Customer:
    if db.scalar(select(Customer).where(Customer.code == payload.code)):
        raise AppError(409, "code_taken", "A customer with this code already exists")
    email = payload.email.lower()
    if db.scalar(select(Customer).where(Customer.email == email)):
        raise AppError(409, "email_taken", "A customer with this email already exists")
    customer = Customer(
        code=payload.code,
        name=payload.name,
        email=email,
        phone=payload.phone,
        credit_limit=money(payload.credit_limit),
        is_active=payload.is_active,
    )
    db.add(customer)
    db.flush()
    return customer


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: int, db: DbSession, _: CurrentUser) -> Customer:
    return get_customer_or_404(db, customer_id)


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int, payload: CustomerUpdate, db: DbSession, _: ManagerUser
) -> Customer:
    customer = get_customer_or_404(db, customer_id)
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"]:
        email = data["email"].lower()
        clash = db.scalar(
            select(Customer).where(Customer.email == email, Customer.id != customer_id)
        )
        if clash:
            raise AppError(409, "email_taken", "A customer with this email already exists")
        data["email"] = email
    if "credit_limit" in data and data["credit_limit"] is not None:
        data["credit_limit"] = money(data["credit_limit"])
    for field, value in data.items():
        setattr(customer, field, value)
    db.flush()
    return customer


@router.delete("/{customer_id}", response_model=MessageOut)
def deactivate_customer(customer_id: int, db: DbSession, _: ManagerUser) -> MessageOut:
    customer = get_customer_or_404(db, customer_id)
    customer.is_active = False
    db.flush()
    return MessageOut(message="Customer deactivated")
