import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.exc import SQLAlchemyError

from app.billing.paypal_router import router as paypal_router
from app.billing.paypal_router import webhook_router as paypal_webhook_router
from app.config import get_settings
from app.db_connect import verify_database_connection  # noqa: F401 — patched in tests
from app.exception_handlers.database import (
    sqlalchemy_error_handler,
    timeout_error_handler,
)
from app.lifespan import app_lifespan
from app.middleware.db_warmup import (
    database_warmup_middleware,
    db_warmup,  # noqa: F401 — patched in tests
)
from app.middleware.request_id import RequestIdMiddleware
from app.middleware.security import security_headers_middleware
from app.rate_limit import limiter
from app.routers import (
    admin,
    auth,
    coming_soon,
    comments,
    favorites,
    free_today,
    genre_rails,
    genres,
    health,
    hero_featured,
    home_sections,
    library,
    movies,
    payments,
    playback,
    podcasts,
    promotions,
    purchases,
    ratings,
    series,
    subscriptions,
    telegram_webhook,
    tv,
    tv5,
    users,
    watch_progress,
)
from app.services.error_alerts import install_error_alerts

logger = logging.getLogger(__name__)
settings = get_settings()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
        lifespan=app_lifespan,
    )
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_exception_handler(TimeoutError, timeout_error_handler)
    app.add_exception_handler(SQLAlchemyError, sqlalchemy_error_handler)
    app.add_middleware(SlowAPIMiddleware)
    # Catalog list responses (movies/series pages) are the main beneficiary —
    # skip tiny bodies (health checks, 204s) where compression overhead isn't worth it.
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    cors_kwargs: dict = {
        "allow_origins": settings.cors_origin_list,
        "allow_credentials": True,
        "allow_methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        "allow_headers": [
            "Authorization",
            "Content-Type",
            "Accept",
            "X-Request-ID",
            "X-Client-Platform",
        ],
        "expose_headers": ["X-Request-ID"],
    }
    if settings.cors_origin_regex:
        cors_kwargs["allow_origin_regex"] = settings.cors_origin_regex
    app.add_middleware(CORSMiddleware, **cors_kwargs)
    app.add_middleware(RequestIdMiddleware)

    app.middleware("http")(security_headers_middleware)
    app.middleware("http")(database_warmup_middleware)

    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(series.router)
    app.include_router(movies.router)
    app.include_router(podcasts.router)
    app.include_router(payments.router)
    app.include_router(paypal_router)
    app.include_router(paypal_webhook_router)
    app.include_router(promotions.router)
    app.include_router(hero_featured.router)
    app.include_router(free_today.router)
    app.include_router(coming_soon.router)
    app.include_router(genre_rails.router)
    app.include_router(home_sections.router)
    app.include_router(playback.router)
    app.include_router(purchases.router)
    app.include_router(subscriptions.router)
    app.include_router(watch_progress.router)
    app.include_router(comments.router)
    app.include_router(favorites.router)
    app.include_router(ratings.router)
    app.include_router(genres.router)
    app.include_router(library.router)
    app.include_router(tv.router)
    app.include_router(tv5.router)
    app.include_router(telegram_webhook.router)
    if settings.baray_enabled:
        from app.routers import webhooks

        app.include_router(webhooks.router)
        if settings.debug:
            from app.routers import payment_test

            app.include_router(payment_test.router)
    app.include_router(admin.router)

    register_health_routes(app)
    # Last, so its request-line middleware is the outermost one.
    install_error_alerts(app, url=settings.alert_relay_url, token=settings.alert_relay_token)
    return app


def register_health_routes(app: FastAPI) -> None:
    app.add_api_route(
        "/health/live",
        health.liveness,
        methods=["GET"],
        tags=["health"],
        response_model=None,
    )
    app.add_api_route(
        "/health",
        health.readiness,
        methods=["GET"],
        tags=["health"],
        response_model=None,
    )


app = create_app()
