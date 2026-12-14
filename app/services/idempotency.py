import hashlib
import json
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import IdempotencyKey, User


def request_fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def execute_idempotent(
    db: Session,
    *,
    key: str | None,
    user: User,
    endpoint: str,
    payload: dict[str, Any],
    action: Callable[[], Any],
    serialize: Callable[[Any], dict[str, Any]],
) -> tuple[dict[str, Any], bool]:
    """Run an action at most once per (user, key).

    Returns (response_body, replayed). A replay returns the stored body without
    re-running the action. Reusing a key with a different payload or endpoint
    is rejected with 409.
    """
    if not key:
        return serialize(action()), False

    fingerprint = request_fingerprint(payload)
    existing = db.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user.id,
            IdempotencyKey.key == key,
        )
    )
    if existing is not None:
        if existing.endpoint != endpoint or existing.request_hash != fingerprint:
            raise AppError(
                409,
                "idempotency_key_reuse",
                "This Idempotency-Key was already used with a different request",
                {"endpoint": existing.endpoint},
            )
        return existing.response_json, True

    result = serialize(action())
    db.add(
        IdempotencyKey(
            user_id=user.id,
            key=key,
            endpoint=endpoint,
            request_hash=fingerprint,
            status_code=201,
            response_json=result,
        )
    )
    db.flush()
    return result, False
