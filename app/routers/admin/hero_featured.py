import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.core.exceptions import ConflictError, NotFoundError
from app.dependencies import AdminUser, DBSession
from app.models.hero_featured_item import HeroFeaturedItem
from app.schemas.hero_featured import (
    HeroFeaturedItemCreate,
    HeroFeaturedItemRead,
    HeroFeaturedItemUpdate,
    HeroFeaturedReorder,
    HeroUploadStart,
    HeroUploadStartRead,
)
from app.services import r2_keys, storage
from app.services.hero_featured import (
    app_for_placement,
    enrich_admin_hero_items,
    reorder_hero_items,
    validate_hero_content,
)
from app.services.response_cache import cache_delete_prefix

router = APIRouter()


@router.get("/hero-featured", response_model=list[HeroFeaturedItemRead])
async def list_admin_hero_featured(db: DBSession, _: AdminUser):
    try:
        result = await db.execute(
            select(HeroFeaturedItem).order_by(
                HeroFeaturedItem.sort_order.asc(),
                HeroFeaturedItem.created_at.desc(),
            )
        )
        items = list(result.scalars().all())
        return await enrich_admin_hero_items(db, items)
    except Exception as exc:
        message = str(exc).lower()
        if (
            "hero_featured_items" in message
            or "does not exist" in message
            or "undefinedtable" in message
        ):
            raise HTTPException(
                status_code=503,
                detail=(
                    "hero_featured_items table is missing. "
                    "Run: cd movie-api && alembic upgrade head (or restart the api container)"
                ),
            ) from exc
        raise HTTPException(status_code=500, detail="Could not load hero featured items") from exc


@router.post("/hero-featured", response_model=HeroFeaturedItemRead, status_code=201)
async def create_admin_hero_featured(
    data: HeroFeaturedItemCreate,
    db: DBSession,
    _: AdminUser,
):
    try:
        await validate_hero_content(
            db,
            content_type=data.content_type,
            content_id=data.content_id,
            video_key=data.video_key,
            youtube_url=data.youtube_url,
            banner_key=data.banner_key,
            placement=data.placement,
        )
    except ValueError as exc:
        raise NotFoundError(str(exc)) from exc

    item = HeroFeaturedItem(**data.model_dump())
    db.add(item)
    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        message = str(exc).lower()
        if "unique" in message or "duplicate" in message:
            raise ConflictError("This title is already featured for this placement") from exc
        raise
    await db.refresh(item)
    await cache_delete_prefix(f"hero:{item.placement}")
    await cache_delete_prefix("home-sections")
    enriched = await enrich_admin_hero_items(db, [item])
    return enriched[0]


@router.put("/hero-featured/reorder", status_code=204)
async def reorder_admin_hero_featured(
    data: HeroFeaturedReorder,
    db: DBSession,
    _: AdminUser,
):
    try:
        placements = await reorder_hero_items(db, data.ids)
    except ValueError as exc:
        raise ConflictError(str(exc)) from exc
    await db.commit()
    for placement in placements:
        await cache_delete_prefix(f"hero:{placement}")
    await cache_delete_prefix("home-sections")


@router.patch("/hero-featured/{item_id}", response_model=HeroFeaturedItemRead)
async def update_admin_hero_featured(
    item_id: uuid.UUID,
    data: HeroFeaturedItemUpdate,
    db: DBSession,
    _: AdminUser,
):
    result = await db.execute(select(HeroFeaturedItem).where(HeroFeaturedItem.id == item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise NotFoundError("Hero featured item not found")

    updates = data.model_dump(exclude_unset=True)
    content_type = updates.get("content_type", item.content_type)
    content_id = updates.get("content_id", item.content_id)
    video_key = updates.get("video_key", item.video_key)
    youtube_url = updates.get("youtube_url", item.youtube_url)
    banner_key = updates.get("banner_key", item.banner_key)
    placement = updates.get("placement") or item.placement
    if app_for_placement(placement) != app_for_placement(item.placement):
        # A slide's title belongs to one app; re-create it for the other app instead.
        raise ConflictError("A slide can't move between Reeltime and TV5")
    if content_type == "custom":
        # Switching to custom drops any catalog reference.
        content_id = None
        updates["content_id"] = None
    media_fields = ("content_type", "content_id", "video_key", "youtube_url", "banner_key")
    if any(key in updates for key in media_fields):
        try:
            await validate_hero_content(
                db,
                content_type=content_type,
                content_id=content_id,
                video_key=video_key,
                youtube_url=youtube_url,
                banner_key=banner_key,
                placement=placement,
            )
        except ValueError as exc:
            raise NotFoundError(str(exc)) from exc

    for field, value in updates.items():
        setattr(item, field, value)

    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        message = str(exc).lower()
        if "unique" in message or "duplicate" in message:
            raise ConflictError("This title is already featured for this placement") from exc
        raise
    await db.refresh(item)
    await cache_delete_prefix(f"hero:{item.placement}")
    await cache_delete_prefix("home-sections")
    enriched = await enrich_admin_hero_items(db, [item])
    return enriched[0]


@router.delete("/hero-featured/{item_id}", status_code=204)
async def delete_admin_hero_featured(
    item_id: uuid.UUID,
    db: DBSession,
    _: AdminUser,
):
    result = await db.execute(select(HeroFeaturedItem).where(HeroFeaturedItem.id == item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise NotFoundError("Hero featured item not found")
    placement = item.placement
    await db.delete(item)
    await db.commit()
    await cache_delete_prefix(f"hero:{placement}")
    await cache_delete_prefix("home-sections")


@router.post("/hero-featured/uploads/start", response_model=HeroUploadStartRead)
async def start_admin_hero_upload(data: HeroUploadStart, _: AdminUser):
    media_id = uuid.uuid4()
    if data.kind == "banner":
        key = r2_keys.hero_banner_key(media_id, data.content_type)
    else:
        key = r2_keys.hero_video_key(media_id, data.content_type)
    upload_url = storage.generate_presigned_upload_url(key, data.content_type)
    return HeroUploadStartRead(key=key, upload_url=upload_url)
