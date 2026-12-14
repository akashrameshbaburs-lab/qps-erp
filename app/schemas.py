from datetime import date, datetime
from math import ceil
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar("T")

Email = Annotated[
    str,
    Field(
        min_length=5,
        max_length=255,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    ),
]
Money = Annotated[float, Field(ge=0, le=999_999_999_999.99)]
TaxRate = Annotated[float, Field(ge=0, le=100)]
PositiveQty = Annotated[int, Field(gt=0, le=1_000_000)]
PageNum = Annotated[int, Field(ge=1)]
PageSize = Annotated[int, Field(ge=1, le=100)]
IdempotencyHeader = Annotated[str | None, Field(max_length=128)]

Role = Literal["ADMIN", "MANAGER", "CLERK"]
POStatus = Literal["DRAFT", "APPROVED", "RECEIVED", "CLOSED"]
SOStatus = Literal["DRAFT", "CONFIRMED", "FULFILLED", "INVOICED"]
InvoiceStatus = Literal["ISSUED", "PARTIALLY_PAID", "PAID", "VOID"]
MovementType = Literal["RECEIPT", "ISSUE", "ADJUSTMENT"]
PaymentMethod = Literal["CASH", "BANK_TRANSFER", "CARD", "CHEQUE"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    page_size: int
    total: int
    pages: int


def make_page(items: list[T], total: int, page: int, page_size: int) -> Page[T]:
    return Page(
        items=items,
        page=page,
        page_size=page_size,
        total=total,
        pages=ceil(total / page_size) if total else 0,
    )


class LoginIn(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=128)


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class UserCreate(BaseModel):
    email: Email
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    role: Role = "CLERK"


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role: Role | None = None
    is_active: bool | None = None

    @field_validator("full_name", "password", "role", "is_active", mode="before")
    @classmethod
    def reject_null(cls, value):
        return value


class CustomerCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=160)
    email: Email
    phone: str | None = Field(default=None, max_length=40)
    credit_limit: Money = 0
    is_active: bool = True


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=40)
    credit_limit: Money | None = None
    is_active: bool | None = None


class CustomerOut(ORMModel):
    id: int
    code: str
    name: str
    email: str
    phone: str | None
    credit_limit: float
    is_active: bool
    created_at: datetime
    updated_at: datetime


class SupplierCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=160)
    email: Email
    phone: str | None = Field(default=None, max_length=40)
    payment_terms_days: int = Field(default=30, ge=0, le=365)
    is_active: bool = True


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=40)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    is_active: bool | None = None


class SupplierOut(ORMModel):
    id: int
    code: str
    name: str
    email: str
    phone: str | None
    payment_terms_days: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProductCreate(BaseModel):
    sku: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=60)
    unit_price: Money
    tax_rate: TaxRate = 0
    reorder_level: int = Field(default=0, ge=0, le=1_000_000)
    is_active: bool = True


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: str | None = Field(default=None, min_length=1, max_length=60)
    unit_price: Money | None = None
    tax_rate: TaxRate | None = None
    reorder_level: int | None = Field(default=None, ge=0, le=1_000_000)
    is_active: bool | None = None


class ProductOut(ORMModel):
    id: int
    sku: str
    name: str
    category: str
    unit_price: float
    tax_rate: float
    reorder_level: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class WarehouseCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=160)
    location: str | None = Field(default=None, max_length=160)
    is_active: bool = True


class WarehouseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    location: str | None = Field(default=None, max_length=160)
    is_active: bool | None = None


class WarehouseOut(ORMModel):
    id: int
    code: str
    name: str
    location: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class StockLevelOut(BaseModel):
    product_id: int
    sku: str
    product_name: str
    warehouse_id: int
    warehouse_code: str
    quantity: int


class MovementOut(ORMModel):
    id: int
    product_id: int
    product_sku: str
    warehouse_id: int
    warehouse_code: str
    movement_type: str
    direction: int
    quantity: int
    unit_cost: float | None
    reference_type: str
    reference_id: int | None
    note: str | None
    created_by: int | None
    created_at: datetime


class AdjustmentIn(BaseModel):
    product_id: int = Field(gt=0)
    warehouse_id: int = Field(gt=0)
    quantity: PositiveQty
    direction: Literal[1, -1]
    unit_cost: Money | None = None
    note: str | None = Field(default=None, max_length=255)


class POLineIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: PositiveQty
    unit_cost: Money


class POCreate(BaseModel):
    supplier_id: int = Field(gt=0)
    warehouse_id: int = Field(gt=0)
    order_date: date | None = None
    expected_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[POLineIn] = Field(min_length=1, max_length=200)


class POLineOut(ORMModel):
    id: int
    product_id: int
    product_sku: str
    quantity: int
    unit_cost: float
    line_total: float


class PurchaseOrderOut(ORMModel):
    id: int
    number: str
    supplier_id: int
    supplier_name: str
    warehouse_id: int
    warehouse_code: str
    status: str
    order_date: date
    expected_date: date | None
    notes: str | None
    total_amount: float
    created_by: int | None
    created_at: datetime
    updated_at: datetime
    lines: list[POLineOut]


class SOLineIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: PositiveQty


class SOCreate(BaseModel):
    customer_id: int = Field(gt=0)
    warehouse_id: int = Field(gt=0)
    order_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[SOLineIn] = Field(min_length=1, max_length=200)


class SOLineOut(ORMModel):
    id: int
    product_id: int
    product_sku: str
    quantity: int
    unit_price: float
    tax_rate: float
    subtotal: float
    tax_amount: float
    line_total: float


class SalesOrderOut(ORMModel):
    id: int
    number: str
    customer_id: int
    customer_name: str
    warehouse_id: int
    warehouse_code: str
    status: str
    order_date: date
    notes: str | None
    total_amount: float
    created_by: int | None
    created_at: datetime
    updated_at: datetime
    lines: list[SOLineOut]


class InvoiceLineOut(ORMModel):
    id: int
    product_id: int
    product_sku: str
    quantity: int
    unit_price: float
    tax_rate: float
    subtotal: float
    tax_amount: float
    line_total: float


class InvoiceOut(ORMModel):
    id: int
    number: str
    sales_order_id: int
    customer_id: int
    customer_name: str
    status: str
    issue_date: date
    due_date: date
    subtotal: float
    tax_total: float
    total: float
    amount_paid: float
    balance: float
    created_at: datetime
    updated_at: datetime
    lines: list[InvoiceLineOut]


class PaymentCreate(BaseModel):
    invoice_id: int = Field(gt=0)
    amount: Annotated[float, Field(gt=0, le=999_999_999_999.99)]
    method: PaymentMethod = "BANK_TRANSFER"
    reference: str | None = Field(default=None, max_length=80)
    paid_at: datetime | None = None


class PaymentOut(ORMModel):
    id: int
    invoice_id: int
    invoice_number: str
    amount: float
    method: str
    reference: str | None
    paid_at: datetime
    created_by: int | None
    created_at: datetime


class SalesByMonthRow(BaseModel):
    month: str
    revenue: float
    invoices: int


class TopCustomerRow(BaseModel):
    customer_id: int
    code: str
    name: str
    revenue: float
    invoice_count: int


class LowStockRow(BaseModel):
    product_id: int
    sku: str
    name: str
    quantity: int
    reorder_level: int
    shortage: int


class SupplierSpendRow(BaseModel):
    supplier_id: int
    code: str
    name: str
    spend: float
    po_count: int


class AgeingRow(BaseModel):
    bucket: str
    invoice_count: int
    amount: float


class InventoryValuationRow(BaseModel):
    product_id: int
    sku: str
    name: str
    quantity: int
    unit_cost: float
    value: float


class MessageOut(BaseModel):
    message: str
