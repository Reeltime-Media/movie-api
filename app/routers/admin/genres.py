from fastapi import APIRouter
from sqlalchemy import select

from app.dependencies import AdminUser, DBSession
from app.models.genre import Genre
from app.schemas.genre import GenreRead

router = APIRouter()


@router.get("/genres", response_model=list[GenreRead])
@router.get("/genres/", response_model=list[GenreRead])
async def admin_list_genres(db: DBSession, _: AdminUser):
    result = await db.execute(select(Genre).order_by(Genre.name))
    return [GenreRead.model_validate(g) for g in result.scalars().all()]
