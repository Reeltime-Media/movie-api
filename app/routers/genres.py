import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.core.platforms import PlatformDep, admin_platforms, platforms_contain
from app.dependencies import AdminUser, DBSession
from app.models.genre import Genre
from app.schemas.genre import GenreCreate, GenreRead, GenreUpdate
from app.services.response_cache import cache_delete_prefix, cache_get_or_set

router = APIRouter(prefix="/genres", tags=["genres"])


@router.get("", response_model=list[GenreRead])
@router.get("/", response_model=list[GenreRead])
async def list_genres(db: DBSession, platform: PlatformDep):
    cache_key = f"genres:platform={platform or 'legacy'}"

    async def _load():
        stmt = select(Genre).order_by(Genre.name)
        if platform is not None:
            stmt = stmt.where(platforms_contain(Genre.platforms, platform))
        result = await db.execute(stmt)
        return [GenreRead.model_validate(g) for g in result.scalars().all()]

    return await cache_get_or_set(cache_key, _load)


@router.post("/", response_model=GenreRead, status_code=201)
async def create_genre(body: GenreCreate, _admin: AdminUser, db: DBSession):
    existing = await db.execute(select(Genre).where(Genre.name == body.name))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Genre already exists")

    genre = Genre(name=body.name, platforms=admin_platforms(body.platforms))
    db.add(genre)
    await db.commit()
    await db.refresh(genre)
    await cache_delete_prefix("genres:")
    return genre


@router.patch("/{genre_id}", response_model=GenreRead)
async def update_genre(
    genre_id: uuid.UUID,
    body: GenreUpdate,
    _admin: AdminUser,
    db: DBSession,
):
    result = await db.execute(select(Genre).where(Genre.id == genre_id))
    genre = result.scalar_one_or_none()
    if genre is None:
        raise HTTPException(status_code=404, detail="Genre not found")

    if body.name is not None:
        existing = await db.execute(
            select(Genre).where(Genre.name == body.name, Genre.id != genre_id)
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="Genre already exists")
        genre.name = body.name
    if "platforms" in body.model_fields_set:
        genre.platforms = admin_platforms(body.platforms)

    await db.commit()
    await db.refresh(genre)
    await cache_delete_prefix("genres:")
    return genre


@router.delete("/{genre_id}", status_code=204)
async def delete_genre(genre_id: uuid.UUID, _admin: AdminUser, db: DBSession):
    result = await db.execute(select(Genre).where(Genre.id == genre_id))
    genre = result.scalar_one_or_none()
    if genre is None:
        raise HTTPException(status_code=404, detail="Genre not found")
    await db.delete(genre)
    await db.commit()
    await cache_delete_prefix("genres:")
