"""In-memory per-IP token bucket rate limiting.

Each client IP owns a bucket of `burst` tokens that refills at
`rate_limit_per_minute / 60` tokens per second. Buckets are process-local; a
multi-worker deployment needs a shared store (Redis) for a global limit. That
trade-off is documented in the README.
"""

import threading
import time
from dataclasses import dataclass

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings
from app.errors import error_response

EXEMPT_PATHS = {"/healthz", "/healthz/ready", "/docs", "/redoc", "/openapi.json"}


@dataclass
class Bucket:
    tokens: float
    updated_at: float


class TokenBucketLimiter:
    def __init__(self, per_minute: int, burst: int) -> None:
        self.per_minute = max(per_minute, 1)
        self.burst = max(burst, 1)
        self.refill_per_second = self.per_minute / 60.0
        self._buckets: dict[str, Bucket] = {}
        self._lock = threading.Lock()

    def consume(self, key: str, now: float | None = None) -> tuple[bool, float, int]:
        """Return (allowed, retry_after_seconds, remaining_tokens)."""
        current = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = Bucket(tokens=float(self.burst), updated_at=current)
                self._buckets[key] = bucket
            elapsed = max(0.0, current - bucket.updated_at)
            bucket.tokens = min(float(self.burst), bucket.tokens + elapsed * self.refill_per_second)
            bucket.updated_at = current
            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                return True, 0.0, int(bucket.tokens)
            needed = (1.0 - bucket.tokens) / self.refill_per_second
            return False, needed, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    @property
    def size(self) -> int:
        return len(self._buckets)


_LIMITER: TokenBucketLimiter | None = None


def get_limiter() -> TokenBucketLimiter:
    global _LIMITER
    settings = get_settings()
    if _LIMITER is None or _LIMITER.per_minute != settings.rate_limit_per_minute:
        _LIMITER = TokenBucketLimiter(settings.rate_limit_per_minute, settings.rate_limit_burst)
    return _LIMITER


def reset_limiter() -> None:
    global _LIMITER
    _LIMITER = None


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        if not settings.rate_limit_enabled or request.url.path in EXEMPT_PATHS:
            return await call_next(request)
        client_ip = request.client.host if request.client else "unknown"
        allowed, retry_after, remaining = get_limiter().consume(client_ip)
        if not allowed:
            response = error_response(
                429,
                "rate_limited",
                "Too many requests",
                {"retry_after_seconds": round(retry_after, 3)},
                headers={"Retry-After": str(max(1, int(retry_after + 0.999)))},
            )
        else:
            response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(settings.rate_limit_per_minute)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
