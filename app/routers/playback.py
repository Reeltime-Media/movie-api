"""Token-gated HLS playback endpoints.

Flow:
  1. GET /playback/{content_id}/authorize  (requires entitlement — a logged-in
     user's purchase/subscription, or a guest's anonymous purchase)
       -> mints a short-lived playback token, returns the master playlist URL.
  2. GET /playback/{content_id}/master.m3u8?t=<token>
       -> rewritten master; rendition refs point at the variant endpoint.
  3. GET /playback/{content_id}/v/{name}?t=<token>
       -> rewritten rendition playlist; segments are presigned R2 URLs.
  4. Player fetches .ts segments directly from R2 via the presigned URLs.

Because the token rides in the URL, this works for both hls.js (MSE) and
Safari's native HLS, with no custom request headers anywhere in the chain.
"""

import re
import uuid

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import select

from app.config import get_settings
from app.core.guest import get_guest_id
from app.core.platforms import PlatformDep
from app.core.security import create_playback_token, verify_playback_token
from app.dependencies import DBSession, OptionalUser
from app.models.content import Content
from app.services import playback
from app.services.content_access import can_access_content, get_published_content_or_404

router = APIRouter(prefix="/playback", tags=["playback"])
settings = get_settings()

_M3U8_MEDIA_TYPE = "application/vnd.apple.mpegurl"
# Rendition playlist filename as written by the transcoder, e.g. "720p.m3u8".
_VARIANT_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.m3u8$")
# Playlists carry presigned/token URLs — never let a shared cache store them.
_NO_STORE = {"Cache-Control": "no-store"}


async def _content_or_404(db, content_id: uuid.UUID) -> Content:
    result = await db.execute(select(Content).where(Content.id == content_id))
    content = result.scalar_one_or_none()
    if not content:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Content not found")
    if not content.hls_master_key:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This title is not ready to stream yet",
        )
    return content


@router.get("/{content_id}/authorize")
async def authorize_playback(
    content_id: uuid.UUID,
    db: DBSession,
    platform: PlatformDep,
    request: Request,
    user: OptionalUser,
):
    """Verify entitlement (logged-in user or anonymous guest_id cookie) and
    hand back a tokenized master playlist URL."""
    content = await get_published_content_or_404(
        db,
        content_id,
        user=user,
        platform=platform,
    )
    guest_id = None if user else get_guest_id(request)
    # Resolve Free-today once — both entitlement checks below reuse it.
    free_today_flag: bool | None = None
    if content.type == "single" and not content.is_free:
        from app.services import free_today as free_today_svc

        free_today_flag = await free_today_svc.is_free_today(db, content.id)
    if not await can_access_content(db, user, guest_id, content, is_free_today=free_today_flag):
        # Customer may have paid KHQR while NBC checks were down / tab closed.
        # One settle attempt here unlocks the movie without a second charge.
        settled = False
        if content.type == "single":
            from app.services.bakong_settle import settle_pending_movie_bakong_for_buyer

            settled = await settle_pending_movie_bakong_for_buyer(
                db,
                content_id=content.id,
                user_id=user.id if user else None,
                guest_id=guest_id,
            )
            if settled:
                await db.commit()
        # Only re-check entitlement when settle may have granted access.
        if not settled or not await can_access_content(
            db, user, guest_id, content, is_free_today=free_today_flag
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this title",
            )
    if not content.hls_master_key:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This title is not ready to stream yet",
        )
    token = create_playback_token(content_id, settings.playback_token_expiry_seconds)
    return {
        "master_url": f"/playback/{content_id}/master.m3u8?t={token}",
        "expires_in": settings.playback_token_expiry_seconds,
    }


@router.get("/{content_id}/master.m3u8")
async def master_playlist(content_id: uuid.UUID, db: DBSession, t: str = Query(...)) -> Response:
    verify_playback_token(t, content_id)
    content = await _content_or_404(db, content_id)
    body = await playback.build_master_playlist(content.hls_master_key, content_id, t)
    return Response(content=body, media_type=_M3U8_MEDIA_TYPE, headers=_NO_STORE)


@router.get("/{content_id}/v/{name}")
async def variant_playlist(
    content_id: uuid.UUID, name: str, db: DBSession, t: str = Query(...)
) -> Response:
    if not _VARIANT_NAME_RE.match(name):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid rendition")
    verify_playback_token(t, content_id)
    content = await _content_or_404(db, content_id)
    body = await playback.build_variant_playlist(
        content.hls_master_key, name, settings.playback_token_expiry_seconds
    )
    return Response(content=body, media_type=_M3U8_MEDIA_TYPE, headers=_NO_STORE)
