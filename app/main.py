import time
import uuid
import logging
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy import text
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.rate_limit import RateLimitMiddleware
from app.core.errors import AppError
from app.db.session import engine
from app.db.base import Base
from app.api.v1.auth import router as auth_router
from app.api.v1.master import router as master_router
from app.api.v1.orders import router as orders_router
from app.api.v1.payments import router as payments_router
from app.api.v1.reports import router as reports_router

configure_logging(settings.log_level)
log = logging.getLogger("qps")

app = FastAPI(title="QPS ERP", version="1.0.0")
app.add_middleware(RateLimitMiddleware, rate_per_minute=settings.rate_limit_per_minute)

@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = rid
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("unhandled_error", extra={"request_id": rid, "method": request.method, "path": request.url.path})
        return JSONResponse(status_code=500, content={"error": {"code": "internal_error", "message": "Internal server error", "details": None}, "request_id": rid})
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Request-ID"] = rid
    log.info("request", extra={"request_id": rid, "method": request.method, "path": request.url.path, "status_code": response.status_code, "duration_ms": duration_ms, "client_ip": request.client.host if request.client else None})
    return response

@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    rid = getattr(request.state, "request_id", None)
    return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}, "request_id": rid})

@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    rid = getattr(request.state, "request_id", None)
    return JSONResponse(status_code=422, content={"error": {"code": "validation_error", "message": "Request validation failed", "details": exc.errors()}, "request_id": rid})

@app.get("/healthz")
def healthz():
    return {"status": "ok"}

@app.get("/healthz/ready")
def ready():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ready", "db": "ok"}
    except Exception as e:
        return JSONResponse(status_code=503, content={"status": "not_ready", "db": str(e)})

app.include_router(auth_router, prefix="/api/v1")
app.include_router(master_router, prefix="/api/v1")
app.include_router(orders_router, prefix="/api/v1")
app.include_router(payments_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")

# Create tables for simple local runs (alembic is source of truth in prod)
@app.on_event("startup")
def on_startup():
    if settings.app_env != "prod":
        Base.metadata.create_all(bind=engine)
