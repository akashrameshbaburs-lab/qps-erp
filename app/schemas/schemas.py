from __future__ import annotations
from datetime import datetime, date
from decimal import Decimal
from pydantic import BaseModel, EmailStr, Field, ConfigDict

class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"

class LoginIn(BaseModel):
    email: EmailStr
    password: str

class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(pattern="^(ADMIN|MANAGER|CLERK)$")

class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: EmailStr
    full_name: str
    role: str
    is_active: bool
    created_at: datetime

class CustomerIn(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    phone: str = ""
    credit_limit: Decimal = Field(default=Decimal("0.00"), ge=0)
    is_active: bool = True

class CustomerOut(CustomerIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime

class SupplierIn(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    payment_terms_days: int = Field(default=30, ge=0, le=365)
    is_active: bool = True

class SupplierOut(SupplierIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime

class ProductIn(BaseModel):
    sku: str = Field(min_length=2, max_length=50)
    name: str = Field(min_length=2, max_length=200)
    category: str = Field(min_length=2, max_length=100)
    unit_price: Decimal = Field(ge=0)
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    reorder_level: int = Field(default=0, ge=0)
    is_active: bool = True

class ProductOut(ProductIn):
    model_config = ConfigDict(from_attributes=True)
    id: int

class WarehouseIn(BaseModel):
    code: str
    name: str
    location: str = ""

class WarehouseOut(WarehouseIn):
    model_config = ConfigDict(from_attributes=True)
    id: int

class StockMovementIn(BaseModel):
    warehouse_id: int
    product_id: int
    qty_delta: int = Field(description="Positive for receipt/adjustment in, negative for issue")
    reason: str = Field(pattern="^(ADJUSTMENT)$")
    ref_type: str = "MANUAL"
    ref_id: int | None = None

class StockMovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    warehouse_id: int
    product_id: int
    qty_delta: int
    reason: str
    ref_type: str
    ref_id: int | None
    created_at: datetime

class POLineIn(BaseModel):
    product_id: int
    qty: int = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)

class POCreate(BaseModel):
    po_number: str
    supplier_id: int
    warehouse_id: int
    order_date: date
    lines: list[POLineIn] = Field(min_length=1)

class POLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_id: int
    qty: int
    unit_cost: Decimal
    line_total: Decimal

class POOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    po_number: str
    supplier_id: int
    warehouse_id: int
    status: str
    order_date: date
    total_amount: Decimal
    created_at: datetime
    lines: list[POLineOut] = []

class SOLineIn(BaseModel):
    product_id: int
    qty: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=0)

class SOCreate(BaseModel):
    so_number: str
    customer_id: int
    warehouse_id: int
    order_date: date
    lines: list[SOLineIn] = Field(min_length=1)

class SOLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_id: int
    qty: int
    unit_price: Decimal
    tax_rate: Decimal
    line_total: Decimal

class SOOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    so_number: str
    customer_id: int
    warehouse_id: int
    status: str
    order_date: date
    subtotal: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    created_at: datetime
    lines: list[SOLineOut] = []

class InvoiceCreate(BaseModel):
    sales_order_id: int
    due_date: date

class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    invoice_number: str
    sales_order_id: int
    customer_id: int
    status: str
    issued_at: datetime
    due_date: date
    total_amount: Decimal
    amount_paid: Decimal

class PaymentIn(BaseModel):
    invoice_id: int
    amount: Decimal = Field(gt=0)
    method: str = Field(pattern="^(CASH|BANK|TRANSFER|UPI)$")
    reference: str = ""

class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    invoice_id: int
    amount: Decimal
    method: str
    reference: str
    paid_at: datetime

class PageMeta(BaseModel):
    page: int
    page_size: int
    total: int

class PageOut(BaseModel):
    items: list
    meta: PageMeta
