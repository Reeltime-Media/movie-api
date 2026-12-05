"""Server-side entitlement checks for catalog and watch progress."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.apps import REELTIME, ROLE_ADMIN
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.platforms import Platform
from app.models.content import Content
from app.models.purchase import Purchase
from app.models.series_purchase import SeriesPurchase
from app.models.subscription import Subscription
from app.models.tv_channel import TVChannel
from app.models.user import User
from app.services import free_today


async def get_published_content_or_404(
    db: AsyncSession,
    content_id: UUID,
    *,
    user: User | None = None,
    platform: Platform | None = None,
) -> Content:
    result = await db.execute(select(Content).where(Content.id == content_id))
    content = result.scalar_one_or_none()
    if not content:
        raise NotFoundError("Content not found")
    if user and user.role == ROLE_ADMIN:
        return content
    if not content.is_published:
        raise NotFoundError("Content not found")
    if (
        platform is not None
        and content.app == REELTIME
        and platform not in (content.platforms or [])
    ):
        raise NotFoundError("Content not found")
    return content


async def user_has_active_subscription(
    db: AsyncSession, user_id: UUID, *, app: str = REELTIME
) -> bool:
    """Whether the user's plan for ``app`` is current. Each app is paid for separately."""
    now = datetime.now(UTC)
    result = await db.execute(
        select(Subscription.id)
        .where(
            Subscription.user_id == user_id,
            Subscription.app == app,
            Subscription.status == "active",
            Subscription.current_period_end > now,
        )
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def user_has_series_purchase(db: AsyncSession, user_id: UUID, series_id: UUID) -> bool:
    """One-time "unlock this series" purchase — an alternative to a
    subscription, scoped to a single series (see payments.py `/series/{slug}/
    unlock-bakong-intent`)."""
    return await has_series_purchase(db, user_id=user_id, series_id=series_id)


async def has_series_purchase(
    db: AsyncSession,
    series_id: UUID,
    *,
    user_id: UUID | None = None,
    guest_id: str | None = None,
) -> bool:
    if user_id is not None:
        owner = SeriesPurchase.user_id == user_id
    elif guest_id:
        owner = SeriesPurchase.guest_id == guest_id
    else:
        return False
    result = await db.execute(
        select(SeriesPurchase.id).where(owner, SeriesPurchase.series_id == series_id).limit(1)
    )
    return result.scalar_one_or_none() is not None


def _movie_is_free(content: Content) -> bool:
    if content.is_free:
        return True
    if content.price_usd is None:
        return True
    return content.price_usd <= Decimal("0")


async def user_can_access_content(db: AsyncSession, user: User, content: Content) -> bool:
    return await can_access_content(db, user, None, content)


async def can_access_content(
    db: AsyncSession,
    user: User | None,
    guest_id: str | None,
    content: Content,
    *,
    is_free_today: bool | None = None,
) -> bool:
    """Same entitlement rules as `user_can_access_content`, plus an anonymous
    `guest_id` fallback for single movies and one-time series unlocks.

    Pass ``is_free_today`` when the caller already resolved Free-today membership
    (e.g. movie detail) to avoid a duplicate DB round-trip.
    """
    if user and user.role == ROLE_ADMIN:
        return True
    if not content.is_published:
        return False
    if content.is_free:
        return True
    content_app = content.app or REELTIME  # unsaved rows get the column default on insert
    if content_app != REELTIME:
        # TV5 is subscription-only: no price, purchase or Free-today rule applies,
        # so an unpriced title is not free unless an admin marked it free.
        if not user:
            return False
        return await user_has_active_subscription(db, user.id, app=content_app)
    if content.type == "single":
        if _movie_is_free(content):
            return True
        # Admin-curated "Free movies today" picks are free while listed.
        listed = (
            is_free_today
            if is_free_today is not None
            else await free_today.is_free_today(db, content.id)
        )
        if listed:
            return True
        if user:
            # Every subscription plan is marketed as "access to all movies",
            # not just series — see lib/pricing-tiers.ts on the client.
            if await user_has_active_subscription(db, user.id):
                return True
            purchase = await db.execute(
                select(Purchase.id)
                .where(
                    Purchase.user_id == user.id,
                    Purchase.content_id == content.id,
                )
                .limit(1)
            )
            return purchase.scalar_one_or_none() is not None
        if guest_id:
            purchase = await db.execute(
                select(Purchase.id)
                .where(
                    Purchase.guest_id == guest_id,
                    Purchase.content_id == content.id,
                )
                .limit(1)
            )
            return purchase.scalar_one_or_none() is not None
        return False
    if content.type == "episode":
        if not content.series_id:
            return False
        if user:
            if await user_has_active_subscription(db, user.id):
                return True
            return await has_series_purchase(db, content.series_id, user_id=user.id)
        if guest_id:
            return await has_series_purchase(db, content.series_id, guest_id=guest_id)
        return False
    if content.type == "podcast":
        # Included with any active subscription plan; no à-la-carte purchase.
        # Free podcasts are already allowed via content.is_free above.
        if not user:
            return False
        return await user_has_active_subscription(db, user.id)
    return False


async def can_access_channel(db: AsyncSession, user: User | None, channel: TVChannel) -> bool:
    """Live TV channels are subscription-gated (no per-channel purchase, unlike
    single movies) unless the channel is marked free."""
    if user and user.role == ROLE_ADMIN:
        return True
    if channel.is_free:
        return True
    if not user:
        return False
    return await user_has_active_subscription(db, user.id)


async def assert_can_track_watch_progress(
    db: AsyncSession,
    user: User,
    content_id: UUID,
) -> Content:
    content = await get_published_content_or_404(db, content_id, user=user)
    if not await user_can_access_content(db, user, content):
        raise ForbiddenError("You do not have access to this title")
    return content
