from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.errors import AppError


def apply_sort(
    stmt: Select[Any],
    sort: str,
    allowed: dict[str, Any],
    default: str,
) -> Select[Any]:
    raw = sort or default
    descending = raw.startswith("-")
    field = raw[1:] if descending else raw
    column = allowed.get(field)
    if column is None:
        raise AppError(
            422,
            "invalid_sort",
            f"Cannot sort by '{field}'",
            {"allowed": sorted(allowed)},
        )
    return stmt.order_by(column.desc() if descending else column.asc())


def count_rows(db: Session, stmt: Select[Any]) -> int:
    return int(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)
