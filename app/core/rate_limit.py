import time
import threading
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

class TokenBucket:
    def __init__(self, rate_per_minute: int):
        self.rate = float(rate_per_minute)
        self.capacity = float(rate_per_minute)
        self.tokens = float(rate_per_minute)
        self.updated = time.monotonic()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            now = time.monotonic()
            elapsed = now - self.updated
            self.updated = now
            self.tokens = min(self.capacity, self.tokens + elapsed * (self.rate / 60.0))
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return True
            return False

class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, rate_per_minute: int = 120):
        super().__init__(app)
        self.rate_per_minute = rate_per_minute
        self.buckets: dict[str, TokenBucket] = {}
        self.lock = threading.Lock()

    def _bucket(self, key: str) -> TokenBucket:
        with self.lock:
            b = self.buckets.get(key)
            if b is None:
                b = TokenBucket(self.rate_per_minute)
                self.buckets[key] = b
            return b

    async def dispatch(self, request: Request, call_next):
        if request.url.path in ("/healthz", "/healthz/ready"):
            return await call_next(request)
        ip = request.client.host if request.client else "unknown"
        if not self._bucket(ip).allow():
            rid = getattr(request.state, "request_id", None)
            return JSONResponse(
                status_code=429,
                content={"error": {"code": "rate_limited", "message": "Too many requests", "details": None}, "request_id": rid},
            )
        return await call_next(request)
