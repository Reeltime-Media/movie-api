"""Public catalog listing / related / movie detail (read path)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.columns import content_list_load_options, series_list_load_options
from app.catalog.coming_soon import is_coming_soon
from app.catalog.free_today import is_free_today
from app.catalog.related import related_movies, related_series
from app.catalog.search import apply_catalog_genre, apply_catalog_search
from app.catalog.series import (
    free_episode_counts_by_series,
    get_series_or_404,
    regions_by_series,
)
from app.core.apps import REELTIME, ROLE_ADMIN
from app.core.exceptions import NotFoundError
from app.core.platforms import Platform, platforms_contain
from app.models.content import Content
from app.models.series import Series
from app.models.user import User
from app.schemas.content import ContentListItemRead, ContentRead
from app.schemas.pagination import build_paginated_response
from app.schemas.series import SeriesListItemRead
from app.services.content_access import can_access_content
from app.services.pagination import paginate_query
from app.services.response_cache import CATALOG_TTL_SECONDS, cache_get_async, cache_set_async


def _apply_platform(stmt, model, platform: Platform | None):
    if platform is not None:
        return stmt.where(platforms_contain(model.platforms, platform))
    return stmt


async def list_published_series(
    db: AsyncSession,
    *,
    platform: Platform | None = None,
    page: int,
    page_size: int,
    search: str | None = None,
    genre: str | None = None,
    free: bool | None = None,
    short: bool | None = None,
    app: str = REELTIME,
):
    cache_key = (
        f"series:app={app}:platform={platform or '*'}:search={search}:genre={genre}:free={free}:"
        f"short={short}:page={page}:page_size={page_size}"
    )
    cached = await cache_get_async(cache_key)
    if cached is not None:
        return cached

    stmt = (
        select(Series)
        .options(series_list_load_options())
        .where(Series.is_published.is_(True), Series.app == app)
        .order_by(Series.sort_order.asc(), Series.created_at.desc())
    )
    stmt = _apply_platform(stmt, Series, platform)
    stmt = apply_catalog_search(stmt, Series, search=search)
    stmt = apply_catalog_genre(stmt, Series, genre=genre)
    if short is not None:
        stmt = stmt.where(Series.is_short_movie.is_(short))
    if free:
        has_free_episode = (
            select(Content.id)
            .where(
                Content.series_id == Series.id,
                Content.is_free.is_(True),
                Content.is_published.is_(True),
            )
            .exists()
        )
        stmt = stmt.where(has_free_episode)
    items, total = await paginate_query(db, stmt, page=page, page_size=page_size)
    ids = [item.id for item in items]
    counts = await free_episode_counts_by_series(db, ids)
    regions = await regions_by_series(db, ids)
    response = build_paginated_response(
        [
            SeriesListItemRead.model_validate(item).model_copy(
                update={
                    "free_episode_count": counts.get(item.id, 0),
                    "region": regions.get(item.id),
                }
            )
            for item in items
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
    await cache_set_async(cache_key, response, ttl_seconds=CATALOG_TTL_SECONDS)
    return response


async def list_related_series(
    db: AsyncSession,
    *,
    platform: Platform | None = None,
    slug: str,
    limit: int = 8,
) -> list[SeriesListItemRead]:
    series = await get_series_or_404(db, slug, published_only=True, app=REELTIME, platform=platform)
    items = await related_series(db, series=series, platform=platform, limit=limit)
    ids = [item.id for item in items]
    counts = await free_episode_counts_by_series(db, ids)
    regions = await regions_by_series(db, ids)
    return [
        SeriesListItemRead.model_validate(item).model_copy(
            update={
                "free_episode_count": counts.get(item.id, 0),
                "region": regions.get(item.id),
            }
        )
        for item in items
    ]


async def get_series_detail(
    db: AsyncSession,
    *,
    platform: Platform | None = None,
    slug: str,
    current_user: User | None,
    app: str = REELTIME,
) -> Series:
    published_only = not current_user or current_user.role != ROLE_ADMIN
    series = await get_series_or_404(db, slug, published_only=published_only, app=app)
    is_admin = bool(current_user and current_user.role == ROLE_ADMIN)
    if platform is not None and not is_admin and platform not in (series.platforms or []):
        raise NotFoundError("Series not found")
    return series


async def list_published_movies(
    db: AsyncSession,
    *,
    platform: Platform | None = None,
    page: int,
    page_size: int,
    search: str | None = None,
    genre: str | None = None,
    free: bool | None = None,
):
    cache_key = (
        f"movies:platform={platform or '*'}:search={search}:genre={genre}:free={free}:"
        f"page={page}:page_size={page_size}"
    )
    cached = await cache_get_async(cache_key)
    if cached is not None:
        return cached

    stmt = (
        select(Content)
        .options(content_list_load_options())
        .where(
            Content.type == "single",
            Content.app == REELTIME,
            Content.is_published.is_(True),
        )
        .order_by(Content.sort_order.asc(), Content.created_at.desc())
    )
    stmt = _apply_platform(stmt, Content, platform)
    stmt = apply_catalog_search(stmt, Content, search=search)
    stmt = apply_catalog_genre(stmt, Content, genre=genre)
    if free:
        stmt = stmt.where(Content.is_free.is_(True))
    items, total = await paginate_query(db, stmt, page=page, page_size=page_size)
    response = build_paginated_response(
        [ContentListItemRead.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    await cache_set_async(cache_key, response, ttl_seconds=CATALOG_TTL_SECONDS)
    return response


async def list_related_movies(
    db: AsyncSession,
    *,
    platform: Platform | None = None,
    slug: str,
    limit: int = 8,
) -> list[ContentListItemRead]:
    stmt = select(Content).where(
        Content.slug == slug,
        Content.type == "single",
        Content.app == REELTIME,
        Content.is_published.is_(True),
    )
    stmt = _apply_platform(stmt, Content, platform)
    result = await db.execute(stmt)
    movie = result.scalar_one_or_none()
    if not movie:
        raise NotFoundError("Movie not found")
    items = await related_movies(db, movie=movie, platform=platform, limit=limit)
    return [ContentListItemRead.model_validate(item) for item in items]


async def get_movie_detail(
    db: AsyncSession,
    *,
    platform: Platform | None = None,
    slug: str,
    current_user: User | None,
    guest_id: str | None,
) -> ContentRead:
    stmt = select(Content).where(
        Content.slug == slug, Content.type == "single", Content.app == REELTIME
    )
    result = await db.execute(stmt)
    movie = result.scalar_one_or_none()
    if not movie:
        raise NotFoundError("Movie not found")

    is_admin = bool(current_user and current_user.role == ROLE_ADMIN)
    if platform is not None and not is_admin and platform not in (movie.platforms or []):
        raise NotFoundError("Movie not found")
    if not movie.is_published and not is_admin:
        if not await is_coming_soon(db, movie.id):
            raise NotFoundError("Movie not found")

    data = ContentRead.model_validate(movie)
    data.is_free_today = await is_free_today(db, movie.id)
    if not await can_access_content(
        db, current_user, guest_id, movie, is_free_today=data.is_free_today
    ):
        data.hls_master_key = None
    return data


async def list_series_episodes(
    db: AsyncSession,
    series: Series,
    *,
    platform: Platform | None = None,
    entitled: bool,
    is_admin: bool,
    page: int,
    page_size: int,
):
    """Published episodes in season order, with stream keys only for viewers who can watch."""
    stmt = (
        select(Content)
        .where(Content.series_id == series.id, Content.is_published.is_(True))
        .order_by(Content.season_number, Content.episode_number)
    )
    stmt = _apply_platform(stmt, Content, platform)
    episodes, total = await paginate_query(db, stmt, page=page, page_size=page_size)
    items: list[ContentRead] = []
    for episode in episodes:
        data = ContentRead.model_validate(episode)
        if not (is_admin or episode.is_free or entitled):
            data.hls_master_key = None
        items.append(data)
    return build_paginated_response(items, total=total, page=page, page_size=page_size)
