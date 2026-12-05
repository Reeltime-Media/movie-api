from __future__ import annotations

import logging

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings

logger = logging.getLogger(__name__)


def _storage_uri() -> str | None:
    """Use Redis for SlowAPI counters when REDIS_URL is set (shared across workers)."""
    url = (get_settings().redis_url or "").strip()
    return url or None


def build_limiter() -> Limiter:
    uri = _storage_uri()
    if uri:
        try:
            return Limiter(key_func=get_remote_address, storage_uri=uri)
        except Exception as exc:
            logger.warning(
                "SlowAPI Redis storage unavailable (%s) — falling back to in-memory "
                "(limits will not be shared across Uvicorn workers)",
                exc,
            )
    else:
        logger.warning(
            "REDIS_URL unset — SlowAPI using in-memory storage "
            "(limits will not be shared across Uvicorn workers)"
        )
    return Limiter(key_func=get_remote_address)


limiter = build_limiter()
