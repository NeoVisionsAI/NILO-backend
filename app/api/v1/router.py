"""Aggregate router for API v1."""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin,
    audio,
    auth,
    landmarks,
    mqtt,
    medical_documents,
    monitoring_actions,
    node_notifications,
    nodes,
    pain_events,
    patients,
    physiological,
    sessions,
    storage,
    users,
)

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(admin.router)
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(nodes.router, prefix="/nodes", tags=["nodes"])
api_router.include_router(
    node_notifications.router,
    prefix="/node-notifications",
    tags=["node-notifications"],
)
api_router.include_router(
    patients.router, prefix="/patients", tags=["patients"]
)
api_router.include_router(
    sessions.router, prefix="/sessions", tags=["sessions"]
)
api_router.include_router(
    monitoring_actions.router,
    prefix="/monitoring-actions",
    tags=["monitoring-actions"],
)
api_router.include_router(
    physiological.router,
    prefix="/physiological",
    tags=["physiological"],
)
api_router.include_router(audio.router, prefix="/audio", tags=["audio"])
api_router.include_router(
    pain_events.router, prefix="/pain-events", tags=["pain-events"]
)
api_router.include_router(
    landmarks.router, prefix="/landmarks", tags=["landmarks"]
)
api_router.include_router(
    medical_documents.router,
    prefix="/medical-documents",
    tags=["medical-documents"],
)
api_router.include_router(storage.router, prefix="/storage", tags=["storage"])
api_router.include_router(mqtt.router, prefix="/mqtt", tags=["mqtt"])
