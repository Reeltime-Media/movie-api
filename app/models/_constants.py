"""Shared constants for SQLAlchemy models."""

SEARCH_VECTOR_SQL = (
    "to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(title_km, '') || ' ' || "
    "coalesce(description, ''))"
)
