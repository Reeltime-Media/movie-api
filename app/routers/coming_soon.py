"""Public Coming Soon picks for the client home page."""

from fastapi import APIRouter

from app.core.platforms import PlatformDep
from app.dependencies import DBSession
from app.schemas.content import ContentListItemRead
from app.services.coming_soon import resolve_coming_soon_movies
from app.services.response_cache import cache_get_or_set

router = APIRouter(prefix="/coming-soon", tags=["coming-soon"])


@router.get("", response_model=list[ContentListItemRead])
@router.get("/", response_model=list[ContentListItemRead])
async def list_coming_soon(db: DBSession, platform: PlatformDep):
    cache_key = f"coming-soon:platform={platform or 'legacy'}"

    async def _load():
        movies = await resolve_coming_soon_movies(db, platform=platform)
        return [ContentListItemRead.model_validate(movie) for movie in movies]

    return await cache_get_or_set(cache_key, _load)
