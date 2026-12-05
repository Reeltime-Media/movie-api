"""Shared utilities for catalog modules."""

from datetime import UTC, datetime


def normalize_genre(name: str) -> str:
    """Collapse whitespace in a genre name."""
    return " ".join(name.strip().split())


def utc_now() -> datetime:
    return datetime.now(UTC)
