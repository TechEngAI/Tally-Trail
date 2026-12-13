"""Pagination for list endpoints (contract §1.4): query parameters and the Page schema.

    @router.get("/platform/orgs", response_model=Page[Org])
    async def list_orgs(params: PageParamsDep, ...): ...

Keyset logic (cursor encoding, apply_keyset, page) lives in app.core.pagination and is
re-exported here.
"""

from typing import Annotated

from fastapi import Depends, Query
from pydantic import BaseModel

from app.core.pagination import (
    Cursor,
    PageParams,
    apply_keyset,
    decode_cursor,
    encode_cursor,
    page,
)

__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "Cursor",
    "Page",
    "PageParams",
    "PageParamsDep",
    "apply_keyset",
    "decode_cursor",
    "encode_cursor",
    "page",
    "page_params",
]

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


class Page[T](BaseModel):
    """List response: {"items": [...], "next_cursor": str | null}."""

    items: list[T]
    next_cursor: str | None


def page_params(
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> PageParams:
    """Query parameters `limit` (1–200, default 50) and `cursor` (invalid → VALIDATION_FAILED)."""
    return PageParams(limit=limit, cursor=decode_cursor(cursor) if cursor else None)


PageParamsDep = Annotated[PageParams, Depends(page_params)]
