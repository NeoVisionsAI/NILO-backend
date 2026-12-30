"""Start/stop patient monitoring with a single active MonitoringSession."""

import logging
from io import BytesIO

from beanie import PydanticObjectId
from fastapi import HTTPException, status

from app.core.config import settings
from app.models.base import utcnow
from app.models.enums import MonitoringSessionStatus, UserRole
from app.models.monitoring_session import MonitoringSession
from app.models.node import Node
from app.models.patient import Patient
from app.models.user import PatientProfile, User
from app.schemas.node_health_mqtt import NodeHealthCheckResponse
from app.services.clinical_patient import sync_clinical_patient
from app.services.monitoring_mqtt import get_node_or_404, publish_monitoring_for_session
from app.services.monitoring_session import require_node
from app.services.node_health_mqtt import require_node_ready_for_monitoring
from app.storage import minio_client

logger = logging.getLogger("nilo.monitoring_lifecycle")


async def _clinical_patient_for_user(user: User) -> Patient:
    if user.type_user != UserRole.PATIENT or user.patient_profile is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User is not a patient",
        )
    patient = await sync_clinical_patient(user)
    if patient is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Clinical patient record missing",
        )
    return patient


async def _close_active_sessions(patient_id: PydanticObjectId) -> None:
    active = await MonitoringSession.find(
        MonitoringSession.patient_id == patient_id,
        MonitoringSession.status == MonitoringSessionStatus.ACTIVE,
    ).to_list()
    now = utcnow()
    for session in active:
        session.status = MonitoringSessionStatus.COMPLETED
        session.ended_at = now
        session.updated_at = now
        await session.save()


def _write_session_marker(patient_id: PydanticObjectId, session_id: PydanticObjectId) -> None:
    key = f"patients/{patient_id}/sessions/{session_id}/.session"
    try:
        client = minio_client.get_minio()
        client.put_object(
            settings.MINIO_BUCKET,
            key,
            BytesIO(b""),
            0,
            content_type="application/octet-stream",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Session marker not written (%s): %s", key, exc)


def _require_mqtt_for_assigned_node(node_id: PydanticObjectId | None) -> None:
    if node_id is None:
        return
    if not settings.MQTT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MQTT is required when a NILO node is assigned to the patient",
        )
    from app.services import mqtt_bus

    if not mqtt_bus.is_mqtt_connected():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MQTT broker not connected",
        )


async def _publish_configure(
    *,
    node: Node,
    session: MonitoringSession,
    patient_id: PydanticObjectId,
    enabled: bool,
) -> tuple[str, str, dict]:
    try:
        return await publish_monitoring_for_session(
            node=node,
            session=session,
            patient_id=patient_id,
            enabled=enabled,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"MQTT publish failed: {exc}",
        ) from exc


async def start_patient_monitoring(
    user: User,
    *,
    verify_node: bool = True,
) -> tuple[User, MonitoringSession, NodeHealthCheckResponse | None]:
    """Open monitoring: health MQTT (si hay nodo), sesión, flags y monitoring.configure."""
    patient = await _clinical_patient_for_user(user)
    profile = user.patient_profile
    assert profile is not None

    node_id = profile.node_id
    _require_mqtt_for_assigned_node(node_id)

    node_health: NodeHealthCheckResponse | None = None
    if node_id is not None:
        await require_node(node_id)
        if verify_node and settings.MQTT_MONITORING_REQUIRE_NODE_HEALTH:
            node_health = await require_node_ready_for_monitoring(node_id)

    if profile.active_session_id is not None:
        existing = await MonitoringSession.get(profile.active_session_id)
        if (
            existing is not None
            and existing.status == MonitoringSessionStatus.ACTIVE
        ):
            profile.monitoring_active = True
            user.updated_at = utcnow()
            await user.save()
            await sync_clinical_patient(user)
            if node_id is not None:
                node = await get_node_or_404(node_id)
                await _publish_configure(
                    node=node,
                    session=existing,
                    patient_id=patient.id,
                    enabled=True,
                )
            return user, existing, node_health

    await _close_active_sessions(patient.id)

    session = MonitoringSession(
        patient_id=patient.id,
        node_id=node_id,
        archive_chunk_seconds=settings.DEFAULT_VIDEO_CHUNK_SECONDS,
        hls_segment_seconds=settings.DEFAULT_HLS_SEGMENT_SECONDS,
    )
    await session.insert()
    session.external_session_id = str(session.id)
    await session.save()

    profile.monitoring_active = True
    profile.active_session_id = session.id
    user.patient_profile = profile
    user.updated_at = utcnow()
    await user.save()
    await sync_clinical_patient(user)
    _write_session_marker(patient.id, session.id)

    if node_id is not None:
        node = await get_node_or_404(node_id)
        try:
            await _publish_configure(
                node=node,
                session=session,
                patient_id=patient.id,
                enabled=True,
            )
        except HTTPException:
            await stop_patient_monitoring(user, notify_node=False)
            raise

    return user, session, node_health


async def stop_patient_monitoring(
    user: User,
    *,
    notify_node: bool = True,
) -> User:
    """Close active session, flags, y monitoring.configure enabled=false."""
    if user.type_user != UserRole.PATIENT or user.patient_profile is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User is not a patient",
        )
    profile = user.patient_profile
    now = utcnow()
    node_id = profile.node_id
    closed_session: MonitoringSession | None = None

    if profile.active_session_id is not None:
        session = await MonitoringSession.get(profile.active_session_id)
        if session is not None and session.status == MonitoringSessionStatus.ACTIVE:
            session.status = MonitoringSessionStatus.COMPLETED
            session.ended_at = now
            session.updated_at = now
            await session.save()
            closed_session = session

    profile.monitoring_active = False
    profile.active_session_id = None
    user.patient_profile = profile
    user.updated_at = now
    await user.save()
    await sync_clinical_patient(user)

    if (
        notify_node
        and node_id is not None
        and closed_session is not None
        and settings.MQTT_ENABLED
    ):
        from app.services import mqtt_bus

        if mqtt_bus.is_mqtt_connected():
            try:
                node = await get_node_or_404(node_id)
                await _publish_configure(
                    node=node,
                    session=closed_session,
                    patient_id=closed_session.patient_id,
                    enabled=False,
                )
            except HTTPException as exc:
                logger.warning("MQTT monitoring stop notify failed: %s", exc.detail)

    return user