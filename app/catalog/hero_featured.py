from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog._utils import utc_now
from app.core.apps import REELTIME, TV5
from app.core.platforms import Platform, platforms_contain
from app.models.content import Content
from app.models.hero_featured_item import HeroFeaturedItem
from app.models.series import Series
from app.schemas.hero_featured import HeroFeaturedItemRead, HeroFeaturedSlideRead

#: Home banner of the TV5 Entertainment app. Placements starting with "tv5" are
#: TV5's: their slides may only feature TV5 titles, and Reeltime's only Reeltime's.
TV5_HOME_PLACEMENT = "tv5_home"


def app_for_placement(placement: str) -> str:
    return TV5 if placement.startswith("tv5") else REELTIME


async def reorder_hero_items(db: AsyncSession, ids: list[UUID]) -> set[str]:
    """Apply a slide order, or nothing if any id is wrong. Returns the placements touched."""
    result = await db.execute(select(HeroFeaturedItem).where(HeroFeaturedItem.id.in_(ids)))
    by_id = {item.id: item for item in result.scalars().all()}
    if len(ids) != len(set(ids)) or set(ids) != set(by_id):
        raise ValueError("These slides changed. Refresh and try again.")
    for index, item_id in enumerate(ids):
        by_id[item_id].sort_order = index
    return {item.placement for item in by_id.values()}


async def list_active_hero_items(
    db: AsyncSession,
    *,
    placement: str = "home",
) -> list[HeroFeaturedItem]:
    now = utc_now()
    stmt = (
        select(HeroFeaturedItem)
        .where(
            HeroFeaturedItem.placement == placement,
            HeroFeaturedItem.is_active.is_(True),
            or_(HeroFeaturedItem.starts_at.is_(None), HeroFeaturedItem.starts_at <= now),
            or_(HeroFeaturedItem.ends_at.is_(None), HeroFeaturedItem.ends_at >= now),
        )
        .order_by(HeroFeaturedItem.sort_order.asc(), HeroFeaturedItem.created_at.desc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def resolve_hero_slides(
    db: AsyncSession,
    *,
    placement: str = "home",
    platform: Platform | None = None,
) -> list[HeroFeaturedSlideRead]:
    items = await list_active_hero_items(db, placement=placement)
    if not items:
        return []
    app = app_for_placement(placement)
    filter_by_platform = app == REELTIME and platform is not None

    # Batch-load all referenced movies and series in two queries (not per-item).
    movie_ids = [item.content_id for item in items if item.content_type == "movie"]
    series_ids = [item.content_id for item in items if item.content_type == "series"]

    movies_by_id: dict[UUID, Content] = {}
    series_by_id: dict[UUID, Series] = {}

    if movie_ids:
        from app.catalog.columns import content_list_load_options

        movie_filters = [
            Content.id.in_(movie_ids),
            Content.type == "single",
            Content.app == app,
            Content.is_published.is_(True),
        ]
        if filter_by_platform:
            movie_filters.append(platforms_contain(Content.platforms, platform))
        result = await db.execute(
            select(Content)
            .options(content_list_load_options())
            .where(*movie_filters)
        )
        movies_by_id = {row.id: row for row in result.scalars().all()}

    if series_ids:
        from app.catalog.columns import series_hero_load_options

        series_filters = [
            Series.id.in_(series_ids),
            Series.is_published.is_(True),
            Series.app == app,
        ]
        if filter_by_platform:
            series_filters.append(platforms_contain(Series.platforms, platform))
        result = await db.execute(
            select(Series)
            .options(series_hero_load_options())
            .where(*series_filters)
        )
        series_by_id = {row.id: row for row in result.scalars().all()}

    slides: list[HeroFeaturedSlideRead] = []
    for item in items:
        slide = _build_slide(item, movies_by_id, series_by_id)
        if slide:
            slides.append(slide)
    return slides


def _build_slide(
    item: HeroFeaturedItem,
    movies_by_id: dict[UUID, Content],
    series_by_id: dict[UUID, Series],
) -> HeroFeaturedSlideRead | None:
    # Uploaded video wins; emit exactly one of video_key / youtube_url.
    # Catalog slides fall back to the title's own trailer when the hero item
    # has no explicit video, unless the admin turned video off for the slide.
    # (video_enabled is None on objects never flushed to the DB — treat as on.)
    allow_video = item.content_type == "custom" or item.video_enabled is not False
    video_key = item.video_key if allow_video else None
    youtube_url = None if (not allow_video or item.video_key) else item.youtube_url

    if item.content_type == "custom":
        return HeroFeaturedSlideRead(
            id=item.id,
            content_type="custom",
            title=item.title or "",
            slug="",
            description=item.description,
            genres=[],
            release_year=None,
            rating=None,
            runtime=None,
            poster_key=item.banner_key,
            banner_key=item.banner_key,
            watch_href=item.link_url,
            sort_order=item.sort_order,
            video_key=video_key,
            youtube_url=youtube_url,
        )

    if item.content_type == "movie":
        movie = movies_by_id.get(item.content_id)
        if not movie:
            return None
        if allow_video and not video_key and not youtube_url:
            youtube_url = movie.trailer_url
        return HeroFeaturedSlideRead(
            id=movie.id,
            content_type="movie",
            title=movie.title,
            title_km=movie.title_km,
            slug=movie.slug,
            description=movie.description,
            genres=movie.genres or [],
            release_year=movie.release_year,
            rating=movie.rating,
            runtime=movie.runtime,
            poster_key=movie.poster_key,
            banner_key=movie.banner_key,
            watch_href=f"/watch?slug={movie.slug}",
            sort_order=item.sort_order,
            video_key=video_key,
            youtube_url=youtube_url,
        )

    if item.content_type == "series":
        series = series_by_id.get(item.content_id)
        if not series:
            return None
        if allow_video and not video_key and not youtube_url:
            youtube_url = series.trailer_url
        return HeroFeaturedSlideRead(
            id=series.id,
            content_type="series",
            title=series.title,
            title_km=series.title_km,
            slug=series.slug,
            description=series.description,
            genres=series.genres or [],
            release_year=series.release_year,
            rating=series.rating,
            runtime="Series",
            poster_key=series.poster_key,
            banner_key=series.banner_key,
            watch_href=f"/watch/series/{series.slug}/1/1",
            sort_order=item.sort_order,
            video_key=video_key,
            youtube_url=youtube_url,
        )

    return None


async def enrich_admin_hero_items(
    db: AsyncSession,
    items: list[HeroFeaturedItem],
) -> list[HeroFeaturedItemRead]:
    if not items:
        return []

    movie_ids = [item.content_id for item in items if item.content_type == "movie"]
    series_ids = [item.content_id for item in items if item.content_type == "series"]

    movies_by_id: dict[UUID, Content] = {}
    series_by_id: dict[UUID, Series] = {}

    if movie_ids:
        result = await db.execute(select(Content).where(Content.id.in_(movie_ids)))
        movies_by_id = {row.id: row for row in result.scalars().all()}

    if series_ids:
        result = await db.execute(select(Series).where(Series.id.in_(series_ids)))
        series_by_id = {row.id: row for row in result.scalars().all()}

    enriched: list[HeroFeaturedItemRead] = []
    for item in items:
        read = HeroFeaturedItemRead.model_validate(item)
        if item.content_type == "movie":
            movie = movies_by_id.get(item.content_id)
            if movie:
                read.content_title = movie.title
                read.content_slug = movie.slug
                # Prefer poster; fall back to banner so admin thumbs aren't blank.
                read.poster_key = movie.poster_key or movie.banner_key
        elif item.content_type == "series":
            series = series_by_id.get(item.content_id)
            if series:
                read.content_title = series.title
                read.content_slug = series.slug
                read.poster_key = series.poster_key or series.banner_key
        elif item.content_type == "custom":
            read.content_title = item.title
            read.poster_key = item.banner_key
        enriched.append(read)

    return enriched


async def validate_hero_content(
    db: AsyncSession,
    *,
    content_type: str,
    content_id: UUID | None,
    video_key: str | None = None,
    youtube_url: str | None = None,
    banner_key: str | None = None,
    placement: str = "home",
) -> None:
    app = app_for_placement(placement)
    if content_type == "custom":
        if content_id is not None:
            raise ValueError("custom slides must not reference catalog content")
        # Image-only slides are just the banner; video slides need a video.
        if not (banner_key or video_key or youtube_url):
            raise ValueError("custom slides require an image, an uploaded video, or a YouTube URL")
        return

    if content_id is None:
        raise ValueError("content_id is required for movie and series slides")

    if content_type == "movie":
        result = await db.execute(
            select(Content.id).where(
                Content.id == content_id,
                Content.type == "single",
                Content.app == app,
            )
        )
        if not result.scalar_one_or_none():
            raise ValueError("Movie not found")
        return

    if content_type == "series":
        result = await db.execute(
            select(Series.id).where(Series.id == content_id, Series.app == app)
        )
        if not result.scalar_one_or_none():
            raise ValueError("Series not found")
        return

    raise ValueError("content_type must be movie, series, or custom")
