import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PaymentIntent(Base):
    __tablename__ = "payment_intents"

    intent_id: Mapped[str] = mapped_column(Text, primary_key=True)
    order_id: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    # Anonymous checkout identity (rt_guest_id cookie token) when there's no user_id.
    guest_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Payment provider: 'baray' (redirect + webhook) | 'bakong' (inline QR + poll) |
    # 'paypal' (redirect to PayPal, capture on return + webhook).
    method: Mapped[str] = mapped_column(
        Text, nullable=False, default="baray", server_default="baray"
    )
    # md5 of the generated KHQR string — Bakong's own correlation key, only set
    # for method='bakong' (there's no webhook, so we poll Bakong with this).
    bakong_md5: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Previous md5 kept across QR regenerate so a late pay on the old QR still settles.
    bakong_prev_md5: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The KHQR string itself, persisted verbatim (it embeds a creation
    # timestamp, so it can't be deterministically regenerated later).
    bakong_qr: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Merchant name embedded in the QR (persist so reuse doesn't need local env).
    bakong_merchant_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the current QR was issued — app-level TTL (library min expiry is 1 day).
    bakong_qr_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # PayPal Orders v2 id and the id of the captured payment (method='paypal' only).
    paypal_order_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    paypal_capture_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # 'single' | 'sub' | 'series'
    content_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content.id"), nullable=True
    )
    # Set only for kind='series' (one-time per-series unlock).
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("series.id"), nullable=True
    )
    # Set for kind='sub' — scopes pending QR reuse to the chosen plan.
    plan_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Snapshotted at checkout so fulfillment uses the terms the buyer paid for.
    plan_interval_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
