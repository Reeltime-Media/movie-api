"""Shared column mixins for SQLAlchemy models."""

from datetime import datetime

from sqlalchemy import DateTime, Text, func
from sqlalchemy.orm import Mapped, mapped_column


class TimestampMixin:
    """Adds created_at and updated_at columns with server-side defaults."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AppScopedMixin:
    """Adds an ``app`` column (reeltime | tv5) with index."""

    app: Mapped[str] = mapped_column(
        Text, nullable=False, default="reeltime", server_default="reeltime", index=True
    )
