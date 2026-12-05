"""Re-assign anonymous guest purchases to a real account on login/register."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.ownership import STATUS_SUPERSEDED
from app.models.payment_intent import PaymentIntent
from app.models.purchase import Purchase
from app.models.series_purchase import SeriesPurchase


def _pending_bakong_conflict_filter(user_id: uuid.UUID):
    """Guest pending Bakong rows that share a unique key with the user's pending ones.

    Matches the partial unique indexes from 0048:
    uq_pending_bakong_movie_user / series_user / sub_user_plan.
    """
    user_pending = and_(
        PaymentIntent.user_id == user_id,
        PaymentIntent.status == "pending",
        PaymentIntent.method == "bakong",
    )
    return and_(
        PaymentIntent.status == "pending",
        PaymentIntent.method == "bakong",
        or_(
            and_(
                PaymentIntent.kind == "single",
                PaymentIntent.content_id.is_not(None),
                PaymentIntent.content_id.in_(
                    select(PaymentIntent.content_id).where(
                        user_pending,
                        PaymentIntent.kind == "single",
                        PaymentIntent.content_id.is_not(None),
                    )
                ),
            ),
            and_(
                PaymentIntent.kind == "series",
                PaymentIntent.series_id.is_not(None),
                PaymentIntent.series_id.in_(
                    select(PaymentIntent.series_id).where(
                        user_pending,
                        PaymentIntent.kind == "series",
                        PaymentIntent.series_id.is_not(None),
                    )
                ),
            ),
            and_(
                PaymentIntent.kind == "sub",
                PaymentIntent.plan_code.is_not(None),
                PaymentIntent.plan_code.in_(
                    select(PaymentIntent.plan_code).where(
                        user_pending,
                        PaymentIntent.kind == "sub",
                        PaymentIntent.plan_code.is_not(None),
                    )
                ),
            ),
        ),
    )


async def claim_guest_purchases(db: AsyncSession, user_id: uuid.UUID, guest_id: str | None) -> None:
    """No-op if there's no guest cookie. Doesn't dedupe against purchases the
    account already owns — a duplicate row is harmless since entitlement
    checks only need one matching purchase.

    Pending Bakong intents are different: unique indexes allow only one pending
    QR per user+product/plan. Conflicting guest pending rows are superseded
    first so the reassignment cannot hit IntegrityError on login.
    """
    if not guest_id:
        return
    await db.execute(
        update(Purchase).where(Purchase.guest_id == guest_id).values(user_id=user_id, guest_id=None)
    )
    await db.execute(
        update(SeriesPurchase)
        .where(SeriesPurchase.guest_id == guest_id)
        .values(user_id=user_id, guest_id=None)
    )
    # Leave unique-index scope (status != pending) before assigning user_id.
    await db.execute(
        update(PaymentIntent)
        .where(PaymentIntent.guest_id == guest_id, _pending_bakong_conflict_filter(user_id))
        .values(status=STATUS_SUPERSEDED, resolved_at=datetime.now(UTC))
    )
    await db.execute(
        update(PaymentIntent)
        .where(PaymentIntent.guest_id == guest_id)
        .values(user_id=user_id, guest_id=None)
    )
