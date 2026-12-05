from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.money import validate_usd_price
from app.core.platforms import Platform
from app.schemas._validators import empty_to_none
from app.schemas.match import MatchDetailsRead, MatchDetailsWrite


class ContentUpdate(BaseModel):
    title: str | None = None
    title_km: str | None = None
    description: str | None = None
    genres: list[str] | None = None
    region: str | None = None
    release_year: int | None = None
    rating: Decimal | None = None
    runtime: str | None = None
    runtime_minutes: int | None = Field(default=None, gt=0)
    trailer_url: str | None = None
    status: str | None = None
    is_published: bool | None = None
    # UTC go-live for scheduled movies; null clears the schedule.
    publish_at: datetime | None = None
    is_free: bool | None = None
    price_usd: Decimal | None = None
    season_number: int | None = None
    episode_number: int | None = None
    sort_order: int | None = None
    # TV5 Kun Khmer matches only; ignored for other titles.
    match: MatchDetailsWrite | None = None
    platforms: list[Platform] | None = None

    @field_validator("title_km")
    @classmethod
    def normalize_title_km(cls, value: str | None) -> str | None:
        return empty_to_none(value)

    @field_validator("region")
    @classmethod
    def normalize_region(cls, value: str | None) -> str | None:
        return empty_to_none(value)

    @field_validator("price_usd")
    @classmethod
    def check_price_usd(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return validate_usd_price(value)


class ContentRead(BaseModel):
    id: UUID
    type: str
    app: str = "reeltime"
    slug: str
    title: str
    title_km: str | None = None
    description: str | None
    series_id: UUID | None
    season_number: int | None
    episode_number: int | None
    genres: list[str]
    region: str | None = None
    release_year: int | None
    rating: Decimal | None
    runtime: str | None
    duration_seconds: int | None
    poster_key: str | None
    banner_key: str | None
    trailer_url: str | None
    hls_master_key: str | None
    audio_key: str | None = None
    price_usd: Decimal | None
    status: str
    is_published: bool
    publish_at: datetime | None = None
    is_free: bool
    sort_order: int = 0
    # True while the movie is in the admin-curated "Free movies today" list.
    is_free_today: bool = False
    transcode_status: str
    platforms: list[Platform] = ["mobile", "tv", "web"]
    match: MatchDetailsRead | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ContentListItemRead(BaseModel):
    id: UUID
    type: str
    slug: str
    title: str
    title_km: str | None = None
    description: str | None
    genres: list[str]
    region: str | None = None
    poster_key: str | None
    banner_key: str | None = None
    price_usd: Decimal | None
    rating: Decimal | None
    runtime: str | None
    release_year: int | None
    is_free: bool
    sort_order: int = 0
    # Lets catalog cards offer a trailer preview without a detail fetch.
    trailer_url: str | None = None
    # Lets catalog cards cache-bust poster/banner URLs after a re-upload.
    updated_at: datetime

    model_config = {"from_attributes": True}


class AdminContentRead(ContentRead):
    """Admin catalog row — unique viewers from watch_progress, purchases from purchases."""

    watch_count: int = 0
    purchase_count: int = 0


class SeasonRead(BaseModel):
    season_number: int
    episodes: list[ContentRead]


class MovieReorder(BaseModel):
    ids: list[UUID]


class PodcastReorder(BaseModel):
    ids: list[UUID]
