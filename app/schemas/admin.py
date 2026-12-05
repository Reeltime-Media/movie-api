import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.apps import REELTIME, TV5, AppName
from app.core.money import validate_usd_price
from app.core.platforms import Platform
from app.schemas.match import MatchDetailsWrite


class TranscodeJobRead(BaseModel):
    id: uuid.UUID
    content_id: uuid.UUID
    source_key: str
    status: str
    attempts: int
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    content_title: str | None = None
    content_type: str | None = None
    content_slug: str | None = None
    series_id: uuid.UUID | None = None
    series_title: str | None = None
    season_number: int | None = None
    episode_number: int | None = None

    model_config = {"from_attributes": True}


class MovieAssetUploadStart(BaseModel):
    video_content_type: str | None = None
    poster_content_type: str | None = None
    banner_content_type: str | None = None


class MovieAssetUploadStartRead(BaseModel):
    source_key: str | None = None
    video_upload_url: str | None = None
    poster_key: str | None = None
    poster_upload_url: str | None = None
    banner_key: str | None = None
    banner_upload_url: str | None = None


class MovieAssetUploadComplete(BaseModel):
    source_key: str | None = None
    poster_key: str | None = None
    banner_key: str | None = None


class DashboardUserSummary(BaseModel):
    total: int
    admins: int
    active: int


class DashboardContentSummary(BaseModel):
    movies: int
    series: int
    published: int
    drafts: int
    review: int
    scheduled: int


class DashboardPaymentSummary(BaseModel):
    total: int
    succeeded: int
    pending: int
    failed: int
    revenue_usd: Decimal


class DashboardTranscodeSummary(BaseModel):
    pending: int
    processing: int
    failed: int


class DashboardSummaryRead(BaseModel):
    users: DashboardUserSummary
    content: DashboardContentSummary
    payments: DashboardPaymentSummary
    transcodes: DashboardTranscodeSummary


class RevenueTimelinePoint(BaseModel):
    date: date
    revenue_usd: Decimal
    payment_count: int


class RevenueKindSlice(BaseModel):
    """Succeeded revenue for one payment kind in the selected period."""

    kind: str  # movies | series | subscriptions
    label: str
    revenue_usd: Decimal
    payment_count: int


class RevenueTimelineRead(BaseModel):
    days: int
    date_from: date | None = None
    date_to: date | None = None
    period_revenue_usd: Decimal
    all_time_revenue_usd: Decimal
    succeeded_payments: int
    points: list[RevenueTimelinePoint]
    by_kind: list[RevenueKindSlice] = []


class TopTitleReportRead(BaseModel):
    id: uuid.UUID
    title: str
    type: str
    status: str
    revenue_usd: Decimal
    purchase_count: int
    watch_count: int
    completion_count: int
    completion_rate: float = 0.0


class AdminMovieCreate(BaseModel):
    title: str
    app: AppName = REELTIME
    # Required for TV5 (every TV5 single title is a Kun Khmer match), refused otherwise.
    match: MatchDetailsWrite | None = None
    title_km: str | None = None
    description: str | None = None
    genres: list[str] = []
    region: str | None = None
    release_year: int | None = None
    rating: Decimal | None = None
    runtime_minutes: int | None = Field(default=None, gt=0)
    price_usd: Decimal = Decimal("0")
    trailer_url: str | None = None
    sort_order: int = 0
    platforms: list[Platform] | None = None

    @field_validator("title")
    @classmethod
    def title_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title is required")
        return value

    @model_validator(mode="after")
    def match_belongs_to_tv5(self) -> "AdminMovieCreate":
        if self.app == TV5 and self.match is None:
            raise ValueError("A TV5 match needs both fighters")
        if self.app != TV5 and self.match is not None:
            raise ValueError("Only TV5 titles have a fight card")
        return self

    @field_validator("title_km")
    @classmethod
    def normalize_title_km(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("region")
    @classmethod
    def normalize_region(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("price_usd")
    @classmethod
    def check_price_usd(cls, value: Decimal) -> Decimal:
        return validate_usd_price(value)


class AdminPodcastCreate(BaseModel):
    title: str
    title_km: str | None = None
    description: str | None = None
    genres: list[str] = Field(default_factory=lambda: ["Horror"])
    release_year: int | None = None
    runtime_minutes: int | None = Field(default=None, gt=0)
    price_usd: Decimal = Decimal("0")
    is_free: bool = False

    @field_validator("title")
    @classmethod
    def title_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title is required")
        return value

    @field_validator("title_km")
    @classmethod
    def normalize_title_km(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("price_usd")
    @classmethod
    def check_price_usd(cls, value: Decimal) -> Decimal:
        return validate_usd_price(value)


class PodcastAssetUploadStart(BaseModel):
    audio_content_type: str | None = None
    poster_content_type: str | None = None


class PodcastAssetUploadStartRead(BaseModel):
    audio_key: str | None = None
    audio_upload_url: str | None = None
    poster_key: str | None = None
    poster_upload_url: str | None = None


class PodcastAssetUploadComplete(BaseModel):
    audio_key: str | None = None
    poster_key: str | None = None


class AdminPaymentRead(BaseModel):
    intent_id: str
    order_id: str
    user_id: uuid.UUID | None
    user_email: str
    user_full_name: str | None
    kind: str
    method: str = "baray"
    content_id: uuid.UUID | None
    amount_usd: Decimal
    status: str
    created_at: datetime
    resolved_at: datetime | None


class AdminPaymentFulfillRead(BaseModel):
    intent_id: str
    order_id: str
    status: str
    resolved_at: datetime | None
