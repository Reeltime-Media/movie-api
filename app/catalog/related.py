"""Related catalog items ranked by shared genres."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.columns import content_list_load_options, series_list_load_options
from app.core.apps import REELTIME
from app.core.platforms import Platform, platforms_contain
from app.models.content import Content
from app.models.series import Series


def _movie_platform_filters(platform: Platform | None):
    return [platforms_contain(Content.platforms, platform)] if platform is not None else []


def _series_platform_filters(platform: Platform | None):
    return [platforms_contain(Series.platforms, platform)] if platform is not None else []


async def related_movies(
    db: AsyncSession,
    *,
    movie: Content,
    platform: Platform | None = None,
    limit: int = 8,
) -> list[Content]:
    genres = [g for g in (movie.genres or []) if g]
    base = [
        Content.type == "single",
        Content.app == REELTIME,
        Content.is_published.is_(True),
        Content.id != movie.id,
        *_movie_platform_filters(platform),
    ]
    stmt = (
        select(Content)
        .options(content_list_load_options())
        .where(*base)
        .order_by(Content.created_at.desc())
        .limit(limit)
    )
    if genres:
        stmt = (
            select(Content)
            .options(content_list_load_options())
            .where(*base, Content.genres.overlap(genres))
            .order_by(Content.created_at.desc())
            .limit(limit)
        )

    result = await db.execute(stmt)
    items = list(result.scalars().all())
    if len(items) >= limit or not genres:
        return items

    existing_ids = {movie.id, *(m.id for m in items)}
    fallback = await db.execute(
        select(Content)
        .options(content_list_load_options())
        .where(
            Content.type == "single",
            Content.app == REELTIME,
            Content.is_published.is_(True),
            Content.id.not_in(existing_ids),
            *_movie_platform_filters(platform),
        )
        .order_by(Content.created_at.desc())
        .limit(limit - len(items))
    )
    return items + list(fallback.scalars().all())


async def related_series(
    db: AsyncSession,
    *,
    series: Series,
    platform: Platform | None = None,
    limit: int = 8,
) -> list[Series]:
    genres = [g for g in (series.genres or []) if g]
    base = [
        Series.is_published.is_(True),
        Series.app == REELTIME,
        Series.id != series.id,
        *_series_platform_filters(platform),
    ]
    stmt = (
        select(Series)
        .options(series_list_load_options())
        .where(*base)
        .order_by(Series.created_at.desc())
        .limit(limit)
    )
    if genres:
        stmt = (
            select(Series)
            .options(series_list_load_options())
            .where(*base, Series.genres.overlap(genres))
            .order_by(Series.created_at.desc())
            .limit(limit)
        )

    result = await db.execute(stmt)
    items = list(result.scalars().all())
    if len(items) >= limit or not genres:
        return items

    existing_ids = {series.id, *(s.id for s in items)}
    fallback = await db.execute(
        select(Series)
        .options(series_list_load_options())
        .where(
            Series.is_published.is_(True),
            Series.app == REELTIME,
            Series.id.not_in(existing_ids),
            *_series_platform_filters(platform),
        )
        .order_by(Series.created_at.desc())
        .limit(limit - len(items))
    )
    return items + list(fallback.scalars().all())
