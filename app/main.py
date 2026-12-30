"""FastAPI application entrypoint for the NILO backend."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core import crypto
from app.core.config import settings
from app.core.security import hash_password
from app.db.mongodb import close_mongo_connection, connect_to_mongo
from app.db.seed import seed_demo_users
from app.services.monitoring_action_catalog import seed_monitoring_action_types
from app.models.enums import UserRole
from app.models.user import User
from app.services.mqtt_bus import start_mqtt_bus, stop_mqtt_bus
from app.services.speech_transcription import warmup_whisper_model
from app.services.system_health import build_health_report
from app.storage.minio_client import ensure_bucket

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("nilo")


async def _bootstrap_root_user() -> None:
    """Create the root admin user on first startup if it does not exist."""
    existing = await User.find_one(
        User.email_bidx == crypto.blind_index(settings.ROOT_EMAIL)
    )
    if existing is None:
        parts = settings.ROOT_FULL_NAME.split(" ", 1)
        name = parts[0]
        lastname = parts[1] if len(parts) > 1 else "Root"
        root = User(
            name=name,
            lastname=lastname,
            type_user=UserRole.ROOT,
            email=settings.ROOT_EMAIL,
            email_bidx=crypto.blind_index(settings.ROOT_EMAIL),
            hashed_password=hash_password(settings.ROOT_PASSWORD),
        )
        await root.insert()
        logger.info("Bootstrapped root user '%s'", settings.ROOT_EMAIL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "CORS allow_origins=%s allow_origin_regex=%s",
        settings.CORS_ORIGINS,
        settings.CORS_ORIGIN_REGEX or "(disabled)",
    )
    logger.info(
        "MinIO internal=%s secure=%s | presign=%s secure=%s",
        settings.MINIO_ENDPOINT,
        settings.MINIO_SECURE,
        settings.MINIO_PUBLIC_ENDPOINT,
        settings.minio_presign_secure(),
    )
    await connect_to_mongo()
    try:
        ensure_bucket()
    except Exception as exc:  # noqa: BLE001 - storage may be down at boot
        logger.warning("Could not ensure MinIO bucket at startup: %s", exc)
    await _bootstrap_root_user()
    await seed_demo_users()
    await seed_monitoring_action_types()
    if settings.TRANSCRIPTION_ENABLED and settings.WHISPER_WARMUP_ON_STARTUP:
        logger.info("Whisper warmup starting (model=%s)…", settings.WHISPER_MODEL)
        try:
            await asyncio.to_thread(warmup_whisper_model)
        except Exception as exc:  # noqa: BLE001
            logger.error("Whisper warmup failed: %s", exc)
    try:
        await start_mqtt_bus()
    except Exception as exc:  # noqa: BLE001
        logger.error("MQTT bus failed to start: %s", exc)
    yield
    await stop_mqtt_bus()
    await close_mongo_connection()


app = FastAPI(
    title=f"{settings.PROJECT_NAME} API",
    version="0.1.0",
    description="Integral patient monitoring platform backend.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
    # JWT en Authorization; no cookies de sesión → más simple y compatible con tablets.
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Accept",
        "Accept-Language",
        "Authorization",
        "Content-Language",
        "Content-Type",
        "Origin",
        "X-Requested-With",
    ],
    max_age=600,
)

app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/health", tags=["health"])
async def health() -> JSONResponse:
    """Liveness + readiness detail (Mongo, MinIO, disk)."""
    report = await build_health_report()
    status_code = 503 if not report.ready else 200
    return JSONResponse(
        content=report.model_dump(),
        status_code=status_code,
    )


@app.get("/health/live", tags=["health"])
async def health_live() -> dict[str, str]:
    """Process is up (ignores dependencies)."""
    return {"status": "ok", "service": settings.PROJECT_NAME}
