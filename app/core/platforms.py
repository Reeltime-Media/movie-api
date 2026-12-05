from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Literal, cast

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy import ColumnElement

Platform = Literal["web", "mobile", "tv"]
ALL_PLATFORMS: tuple[Platform, ...] = ("mobile", "tv", "web")
ALLOWED = frozenset(ALL_PLATFORMS)
HEADER_NAME = "x-client-platform"


def normalize_platforms(values: Sequence[str] | None) -> list[Platform]:
    if values is None:
        return list(ALL_PLATFORMS)
    cleaned = sorted({str(v).strip().lower() for v in values if str(v).strip()})
    if not cleaned:
        raise ValueError("platforms must include at least one of: web, mobile, tv")
    unknown = [v for v in cleaned if v not in ALLOWED]
    if unknown:
        raise ValueError(f"unknown platforms: {unknown}")
    return cast(list[Platform], cleaned)


def admin_platforms(values: Sequence[str] | None) -> list[Platform]:
    """Normalize admin create/update payload; invalid values become HTTP 422."""
    try:
        return normalize_platforms(values)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def platforms_contain(column, platform: str) -> ColumnElement[bool]:
    """PostgreSQL ARRAY contains single-element array (platform ∈ column)."""
    return column.contains([platform])


def resolve_platform(
    platform: str | None = Query(None, description="web | mobile | tv"),
    x_client_platform: str | None = Header(None, alias="X-Client-Platform"),
) -> Platform | None:
    """Optional client surface.

    Missing platform keeps legacy unfiltered catalog behavior (store apps
    that have not shipped X-Client-Platform yet). Invalid values still 400.
    When set, list/detail filter by platforms containment.
    """
    raw = (platform or x_client_platform or "").strip().lower()
    if not raw:
        return None
    if raw not in ALLOWED:
        raise HTTPException(status_code=400, detail="platform must be web, mobile, or tv")
    return cast(Platform, raw)


PlatformDep = Annotated[Platform | None, Depends(resolve_platform)]
