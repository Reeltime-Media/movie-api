"""Admin CRUD persists catalog platform visibility."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.platforms import ALL_PLATFORMS
from app.models.content import Content
from app.models.genre import Genre
from app.models.home_section import HomeSection
from app.models.series import Series
from app.routers import genres as genres_router
from app.routers import series as series_router
from app.routers.admin import genres as admin_genres
from app.routers.admin import home_sections as admin_home_sections
from app.routers.admin import movies as admin_movies
from app.schemas.admin import AdminMovieCreate
from app.schemas.content import ContentUpdate
from app.schemas.genre import GenreCreate, GenreUpdate
from app.schemas.home_section import HomeSectionCreate, HomeSectionUpdate
from app.schemas.series import CreateSeriesBody, SeriesUpdate

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


async def _noop_async(*_args, **_kwargs):
    return None


class FakeResult:
    def __init__(self, row=None, rows=None):
        self._row = row
        self._rows = rows or []

    def scalar_one_or_none(self):
        return self._row

    def scalars(self):
        return self

    def all(self):
        return self._rows


class MovieCaptureDb:
    def __init__(self, movie: Content | None = None):
        self.movie = movie
        self.added: list[object] = []

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, Content):
            self.movie = obj

    async def flush(self):
        return None

    async def execute(self, _statement):
        return FakeResult(self.movie)

    async def commit(self):
        return None


def _movie(**overrides) -> Content:
    defaults = {
        "id": uuid.uuid4(),
        "type": "single",
        "app": "reeltime",
        "slug": "test-movie",
        "title": "Test Movie",
        "genres": [],
        "platforms": ["web"],
        "status": "draft",
        "is_published": False,
        "is_free": False,
        "sort_order": 0,
        "transcode_status": "pending",
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    defaults.update(overrides)
    return Content(**defaults)


@pytest.mark.asyncio
async def test_create_movie_defaults_all_platforms(monkeypatch):
    db = MovieCaptureDb()

    async def fake_slug(_title, _db):
        return "new-movie"

    async def fake_get(_db, movie_id):
        movie = db.movie
        if movie is not None:
            movie.is_free = False
            movie.created_at = _NOW
            movie.updated_at = _NOW
        return movie

    monkeypatch.setattr(admin_movies, "unique_content_slug", fake_slug)
    monkeypatch.setattr(admin_movies, "_get_movie_with_match", fake_get)
    monkeypatch.setattr(admin_movies, "cache_delete_prefix", _noop_async)

    created = await admin_movies.create_admin_movie_draft(
        AdminMovieCreate(title="New"), db, None
    )
    assert db.movie is not None
    assert db.movie.platforms == list(ALL_PLATFORMS)
    assert created.platforms == list(ALL_PLATFORMS)


@pytest.mark.asyncio
async def test_create_movie_with_web_only(monkeypatch):
    db = MovieCaptureDb()

    async def fake_slug(_title, _db):
        return "web-only"

    async def fake_get(_db, movie_id):
        movie = db.movie
        if movie is not None:
            movie.is_free = False
            movie.created_at = _NOW
            movie.updated_at = _NOW
        return movie

    monkeypatch.setattr(admin_movies, "unique_content_slug", fake_slug)
    monkeypatch.setattr(admin_movies, "_get_movie_with_match", fake_get)
    monkeypatch.setattr(admin_movies, "cache_delete_prefix", _noop_async)

    created = await admin_movies.create_admin_movie_draft(
        AdminMovieCreate(title="Web Only", platforms=["web"]), db, None
    )
    assert db.movie.platforms == ["web"]
    assert created.platforms == ["web"]


@pytest.mark.asyncio
async def test_patch_movie_empty_platforms_422(monkeypatch):
    movie = _movie()
    db = MovieCaptureDb(movie)
    monkeypatch.setattr(admin_movies, "cache_delete_prefix", _noop_async)

    with pytest.raises(HTTPException) as exc:
        await admin_movies.update_admin_movie(
            movie.id, ContentUpdate(platforms=[]), db, None
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_get_admin_movie_returns_platforms(monkeypatch):
    movie = _movie(platforms=["web", "tv"])
    db = MovieCaptureDb(movie)

    async def fake_watch(_db, ids):
        return {movie.id: 0}

    async def fake_purchase(_db, ids):
        return {movie.id: 0}

    async def fake_get(_db, movie_id):
        return movie

    monkeypatch.setattr(admin_movies, "watch_counts_for_content", fake_watch)
    monkeypatch.setattr(admin_movies, "purchase_counts_for_content", fake_purchase)
    monkeypatch.setattr(admin_movies, "_get_movie_with_match", fake_get)

    read = await admin_movies.get_admin_movie(movie.id, db, None)
    assert read.platforms == ["web", "tv"]


@pytest.mark.asyncio
async def test_create_series_persists_platforms(monkeypatch):
    stored: dict[str, Series] = {}

    class SeriesDb:
        def add(self, obj):
            if isinstance(obj, Series):
                stored["series"] = obj

        async def commit(self):
            return None

        async def refresh(self, series):
            series.created_at = _NOW
            series.updated_at = _NOW

    db = SeriesDb()

    async def fake_series_slug(_title, _db):
        return "my-series"

    monkeypatch.setattr(series_router, "unique_series_slug", fake_series_slug)

    created = await series_router.create_series(
        CreateSeriesBody(title="S", monthly_price_usd=Decimal("1.00"), platforms=["mobile"]),
        db,
        None,
    )
    assert stored["series"].platforms == ["mobile"]
    assert created.platforms == ["mobile"]


@pytest.mark.asyncio
async def test_patch_series_empty_platforms_422(monkeypatch):
    series = Series(
        id=uuid.uuid4(),
        slug="s",
        title="S",
        genres=[],
        monthly_price_usd=Decimal("1"),
        is_short_movie=False,
        is_published=False,
        status="draft",
        platforms=["web"],
        created_at=_NOW,
        updated_at=_NOW,
    )

    class SeriesDb:
        async def commit(self):
            return None

        async def refresh(self, _series):
            return None

    async def fake_get(_db, _slug):
        return series

    monkeypatch.setattr(series_router, "get_series_or_404", fake_get)

    with pytest.raises(HTTPException) as exc:
        await series_router.update_series(
            "s", SeriesUpdate(platforms=[]), SeriesDb(), None
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_create_home_section_and_get_platforms(monkeypatch):
    class SectionDb:
        def __init__(self):
            self.section = None

        def add(self, obj):
            if isinstance(obj, HomeSection):
                obj.id = uuid.uuid4()
                obj.created_at = _NOW
                obj.updated_at = _NOW
                self.section = obj

        async def commit(self):
            return None

        async def refresh(self, obj):
            return None

        async def execute(self, statement):
            return FakeResult(self.section)

        async def get(self, _model, _key):
            return self.section

    db = SectionDb()

    async def fake_validate(_db, *, section_type, genre_name):
        return genre_name

    async def fake_get_admin(_db, section_id):
        from app.schemas.home_section import HomeSectionAdminRead

        return HomeSectionAdminRead.model_validate(db.section, from_attributes=True)

    monkeypatch.setattr(admin_home_sections, "validate_section_create", fake_validate)
    monkeypatch.setattr(admin_home_sections, "get_section_admin", fake_get_admin)
    monkeypatch.setattr(admin_home_sections, "_invalidate", _noop_async)

    read = await admin_home_sections.admin_create_home_section(
        HomeSectionCreate(type="custom", title="Custom", platforms=["tv"]),
        db,
        None,
    )
    assert db.section.platforms == ["tv"]
    assert read.platforms == ["tv"]


@pytest.mark.asyncio
async def test_patch_home_section_empty_platforms_422(monkeypatch):
    section = HomeSection(
        id=uuid.uuid4(),
        type="custom",
        title="Custom",
        is_visible=True,
        sort_order=0,
        platforms=["web"],
        created_at=_NOW,
        updated_at=_NOW,
    )

    class SectionDb:
        async def execute(self, _statement):
            return FakeResult(section)

        async def commit(self):
            return None

    monkeypatch.setattr(admin_home_sections, "_invalidate", _noop_async)

    with pytest.raises(HTTPException) as exc:
        await admin_home_sections.admin_update_home_section(
            section.id,
            HomeSectionUpdate(platforms=[]),
            SectionDb(),
            None,
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_admin_list_genres_returns_all_without_platform_filter():
    tv_only = Genre(
        id=uuid.uuid4(),
        name="Kun Khmer",
        platforms=["tv"],
        created_at=_NOW,
    )
    web_only = Genre(
        id=uuid.uuid4(),
        name="Drama",
        platforms=["web"],
        created_at=_NOW,
    )

    class GenreListDb:
        async def execute(self, _statement):
            return FakeResult(rows=[tv_only, web_only])

    listed = await admin_genres.admin_list_genres(GenreListDb(), None)
    names = {g.name for g in listed}
    assert names == {"Kun Khmer", "Drama"}
    assert {tuple(g.platforms) for g in listed} == {("tv",), ("web",)}


@pytest.mark.asyncio
async def test_create_and_get_genre_platforms(monkeypatch):
    class GenreDb:
        def __init__(self):
            self.genre = None
            self._existing = None

        def add(self, obj):
            if isinstance(obj, Genre):
                obj.id = uuid.uuid4()
                obj.created_at = _NOW
                self.genre = obj

        async def execute(self, _statement):
            return FakeResult(self._existing)

        async def commit(self):
            return None

        async def refresh(self, obj):
            return None

    db = GenreDb()

    monkeypatch.setattr(genres_router, "cache_delete_prefix", _noop_async)

    created = await genres_router.create_genre(
        GenreCreate(name="Drama", platforms=["web"]), None, db
    )
    assert db.genre.platforms == ["web"]
    assert created.platforms == ["web"]


@pytest.mark.asyncio
async def test_patch_genre_empty_platforms_422(monkeypatch):
    genre = Genre(id=uuid.uuid4(), name="Drama", platforms=["web"], created_at=_NOW)

    class GenreDb:
        async def execute(self, _statement):
            return FakeResult(genre)

        async def commit(self):
            return None

        async def refresh(self, _genre):
            return None

    monkeypatch.setattr(genres_router, "cache_delete_prefix", _noop_async)

    with pytest.raises(HTTPException) as exc:
        await genres_router.update_genre(
            genre.id, GenreUpdate(platforms=[]), None, GenreDb()
        )
    assert exc.value.status_code == 422