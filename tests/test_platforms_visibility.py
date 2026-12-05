"""Public catalog visibility per client platform."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

os.environ.setdefault("DEBUG", "true")
os.environ.setdefault("SECRET_KEY", "test-secret-key-thirty-two-characters-min")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/db")
os.environ.setdefault("R2_ACCOUNT_ID", "test")
os.environ.setdefault("R2_ACCESS_KEY_ID", "test")
os.environ.setdefault("R2_SECRET_ACCESS_KEY", "test")
os.environ.setdefault("R2_BUCKET_NAME", "movies")
os.environ.setdefault("R2_PUBLIC_URL", "https://cdn.example.com")

from decimal import Decimal

from app.catalog import hero_featured, listing
from app.catalog.coming_soon import resolve_coming_soon_movies
from app.catalog.home_sections import resolve_public_sections
from app.core.exceptions import NotFoundError
from app.core.platforms import PlatformDep
from app.dependencies.db import get_db
from app.models.content import Content
from app.models.genre import Genre
from app.models.hero_featured_item import HeroFeaturedItem
from app.models.home_section import HomeSection, HomeSectionItem
from app.models.series import Series
from app.routers import free_today as free_today_router
from app.routers import genres as genres_router
from app.routers.admin import home_sections as admin_home_sections

_NOW = datetime.now(UTC)


def _movie(*, slug: str, platforms: list[str]) -> Content:
    return Content(
        id=uuid.uuid4(),
        type="single",
        app="reeltime",
        slug=slug,
        title=slug,
        genres=[],
        is_published=True,
        is_free=False,
        sort_order=0,
        platforms=platforms,
        updated_at=_NOW,
    )


WEB_ONLY = _movie(slug="web-only", platforms=["web"])
MOBILE_ONLY = _movie(slug="mobile-only", platforms=["mobile"])
ALL_SURFACES = _movie(slug="everywhere", platforms=["mobile", "tv", "web"])


def _series(*, slug: str, platforms: list[str]) -> Series:
    return Series(
        id=uuid.uuid4(),
        slug=slug,
        app="reeltime",
        title=slug,
        genres=[],
        is_published=True,
        platforms=platforms,
        monthly_price_usd=Decimal("0"),
        sort_order=0,
    )


WEB_ONLY_SERIES = _series(slug="web-series", platforms=["web"])


class FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        if not self._rows:
            return None
        return self._rows[0]


class FakeResult:
    def __init__(self, rows=()):
        if rows is None:
            rows = ()
        if not isinstance(rows, (list, tuple)):
            rows = (rows,)
        self._rows = list(rows)

    def scalars(self):
        return FakeScalars(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class FakeDb:
    async def execute(self, statement):
        return FakeResult(None)


def _platform_from_stmt(stmt) -> str:
    compiled = stmt.compile(dialect=postgresql.dialect())
    for value in compiled.params.values():
        if isinstance(value, (list, tuple)) and len(value) == 1:
            candidate = str(value[0]).lower()
            if candidate in ("web", "mobile", "tv"):
                return candidate
    raise AssertionError(f"platform not found in {compiled.params!r}")


def _filter_movies(platform: str) -> list[Content]:
    return [m for m in (WEB_ONLY, MOBILE_ONLY, ALL_SURFACES) if platform in m.platforms]


@pytest.fixture
def listing_mocks(monkeypatch):
    captured: dict[str, object] = {}

    async def no_cache(_key):
        return None

    async def no_store(*_args, **_kwargs):
        return None

    async def fake_paginate(db, stmt, page=1, page_size=20, scalar=True):
        platform = _platform_from_stmt(stmt)
        items = _filter_movies(platform)
        captured["platform"] = platform
        return items, len(items)

    monkeypatch.setattr(listing, "cache_get_async", no_cache)
    monkeypatch.setattr(listing, "cache_set_async", no_store)
    monkeypatch.setattr(listing, "paginate_query", fake_paginate)
    return captured


def test_web_only_movie_in_web_list_not_mobile(listing_mocks):
    web = asyncio.run(listing.list_published_movies(FakeDb(), platform="web", page=1, page_size=50))
    mobile = asyncio.run(
        listing.list_published_movies(FakeDb(), platform="mobile", page=1, page_size=50)
    )
    web_slugs = {item.slug for item in web.items}
    mobile_slugs = {item.slug for item in mobile.items}

    assert "web-only" in web_slugs
    assert "web-only" not in mobile_slugs
    assert "mobile-only" in mobile_slugs
    assert listing_mocks["platform"] == "mobile"


def test_mobile_detail_404_for_web_only_movie():
    db = FakeDb()

    async def execute(_stmt):
        return FakeResult(WEB_ONLY)

    db.execute = execute

    with pytest.raises(NotFoundError):
        asyncio.run(
            listing.get_movie_detail(
                db,
                platform="mobile",
                slug="web-only",
                current_user=None,
                guest_id=None,
            )
        )


class HomeSectionsDb:
    def __init__(self, sections, items, movies):
        self.sections = sections
        self.items = items
        self.movies = movies

    async def execute(self, statement):
        text = str(statement).lower()
        if "from home_sections" in text and "home_section_items" not in text:
            return FakeResult(self.sections)
        if "home_section_items" in text:
            return FakeResult(self.items)
        if "from content" in text:
            platform: str | None = None
            if "platforms" in text:
                try:
                    platform = _platform_from_stmt(statement)
                except AssertionError:
                    platform = None
            allowed = [
                movie for movie in self.movies if platform is None or platform in movie.platforms
            ]
            return FakeResult(allowed)
        return FakeResult([])


def test_home_section_hidden_when_not_on_platform():
    web_section = HomeSection(
        id=uuid.uuid4(),
        type="trending",
        is_visible=True,
        sort_order=0,
        platforms=["web"],
    )
    tv_section = HomeSection(
        id=uuid.uuid4(),
        type="custom",
        title="TV picks",
        is_visible=True,
        sort_order=1,
        platforms=["tv"],
    )
    db = HomeSectionsDb([web_section, tv_section], [], [])

    sections = asyncio.run(resolve_public_sections(db, platform="tv"))

    assert [s.type for s in sections] == ["custom"]


def test_home_section_item_filtered_by_movie_platform():
    section = HomeSection(
        id=uuid.uuid4(),
        type="custom",
        is_visible=True,
        sort_order=0,
        platforms=["web", "mobile", "tv"],
    )
    web_item = HomeSectionItem(
        id=uuid.uuid4(),
        section_id=section.id,
        item_kind="movie",
        ref_id=WEB_ONLY.id,
        sort_order=0,
    )
    mobile_item = HomeSectionItem(
        id=uuid.uuid4(),
        section_id=section.id,
        item_kind="movie",
        ref_id=MOBILE_ONLY.id,
        sort_order=1,
    )
    db = HomeSectionsDb([section], [web_item, mobile_item], [WEB_ONLY, MOBILE_ONLY])

    sections = asyncio.run(resolve_public_sections(db, platform="web"))

    assert len(sections) == 1
    assert [m.slug for m in sections[0].movies] == ["web-only"]


class GenreListDb:
    def __init__(self, genres: list[Genre]):
        self.genres = genres

    async def execute(self, statement):
        platform = _platform_from_stmt(statement)
        visible = [g for g in self.genres if platform in g.platforms]
        return FakeResult(visible)


def test_genre_list_filters_by_platform(monkeypatch):
    genres = [
        Genre(
            id=uuid.uuid4(),
            name="Action",
            platforms=["web", "mobile", "tv"],
            created_at=_NOW,
        ),
        Genre(id=uuid.uuid4(), name="WebOnly", platforms=["web"], created_at=_NOW),
    ]
    db = GenreListDb(genres)

    async def cache_get_or_set(_key, loader):
        return await loader()

    monkeypatch.setattr(genres_router, "cache_get_or_set", cache_get_or_set)

    app = FastAPI()
    app.include_router(genres_router.router)

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    response = client.get("/genres/?platform=tv")
    assert response.status_code == 200
    names = {row["name"] for row in response.json()}
    assert names == {"Action"}


def test_coming_soon_respects_platform():
    movies = [WEB_ONLY, MOBILE_ONLY]

    class ComingSoonDb:
        async def execute(self, statement):
            text = str(statement).lower()
            if "from content" in text and "platforms" in text:
                platform = _platform_from_stmt(statement)
                return FakeResult([m for m in movies if platform in m.platforms])
            return FakeResult([])

    web = asyncio.run(resolve_coming_soon_movies(ComingSoonDb(), platform="web"))
    mobile = asyncio.run(resolve_coming_soon_movies(ComingSoonDb(), platform="mobile"))

    assert [m.slug for m in web] == ["web-only"]
    assert [m.slug for m in mobile] == ["mobile-only"]


def test_free_today_missing_platform_allows_legacy(monkeypatch):
    seen: list[str | None] = []

    async def fake_resolve(_db, *, platform, **_kwargs):
        seen.append(platform)
        return []

    async def cache_get_or_set(_key, loader):
        return await loader()

    monkeypatch.setattr(free_today_router, "resolve_free_today_movies", fake_resolve)
    monkeypatch.setattr(free_today_router, "cache_get_or_set", cache_get_or_set)

    app = FastAPI()
    app.include_router(free_today_router.router)

    async def override_db():
        yield FakeDb()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app, raise_server_exceptions=False)

    assert client.get("/free-today/").status_code == 200
    assert seen[-1] is None
    assert client.get("/free-today/", headers={"X-Client-Platform": "web"}).status_code == 200
    assert seen[-1] == "web"


def test_series_detail_404_when_not_on_platform():
    db = FakeDb()

    async def execute(_stmt):
        return FakeResult(WEB_ONLY_SERIES)

    db.execute = execute

    with pytest.raises(NotFoundError):
        asyncio.run(
            listing.get_series_detail(
                db,
                platform="mobile",
                slug="web-series",
                current_user=None,
            )
        )


def test_hero_slides_skip_movie_not_on_platform():
    item = HeroFeaturedItem(
        id=uuid.uuid4(),
        content_type="movie",
        content_id=WEB_ONLY.id,
        placement="home",
        is_active=True,
        sort_order=0,
    )

    class HeroDb:
        async def execute(self, statement):
            text = str(statement).lower()
            if "hero_featured_items" in text:
                return FakeResult([item])
            if "from content" in text and "platforms" in text:
                platform = _platform_from_stmt(statement)
                allowed = [m for m in [WEB_ONLY] if platform in m.platforms]
                return FakeResult(allowed)
            return FakeResult([])

    web = asyncio.run(hero_featured.resolve_hero_slides(HeroDb(), placement="home", platform="web"))
    mobile = asyncio.run(
        hero_featured.resolve_hero_slides(HeroDb(), placement="home", platform="mobile")
    )

    assert len(web) == 1
    assert web[0].slug == "web-only"
    assert mobile == []


def test_admin_home_invalidate_uses_cache_prefix(monkeypatch):
    deleted: list[str] = []

    async def capture_prefix(prefix: str) -> None:
        deleted.append(prefix)

    async def capture_delete(key: str) -> None:
        deleted.append(key)

    monkeypatch.setattr(admin_home_sections, "cache_delete_prefix", capture_prefix)
    monkeypatch.setattr(admin_home_sections, "cache_delete", capture_delete)

    asyncio.run(admin_home_sections._invalidate())

    assert "home-sections" in deleted
    assert "free-today" in deleted
    assert "coming-soon" in deleted
    assert "hero:home" in deleted


def test_missing_platform_is_legacy_none():
    app = FastAPI()

    @app.get("/catalog-probe")
    async def catalog_probe(platform: PlatformDep):
        return {"platform": platform}

    client = TestClient(app, raise_server_exceptions=False)

    missing = client.get("/catalog-probe")
    assert missing.status_code == 200
    assert missing.json()["platform"] is None

    bad = client.get("/catalog-probe", headers={"X-Client-Platform": "desktop"})
    assert bad.status_code == 400

    via_header = client.get("/catalog-probe", headers={"X-Client-Platform": "web"})
    assert via_header.status_code == 200
    assert via_header.json()["platform"] == "web"
