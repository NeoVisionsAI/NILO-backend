"""Publish MQTT commands (staff) y laboratorio para la UI."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import require_staff
from app.core.config import settings
from app.models.user import User
from app.schemas.mqtt_lab import (
    MqttInboxItem,
    MqttInboxResponse,
    MqttLabHints,
    MqttSimulateNodeNotificationRequest,
    MqttTestPublishRequest,
)
from app.services import mqtt_bus
from app.schemas.monitoring_mqtt import (
    MonitoringConfigureMqttBody,
    MonitoringConfigureMqttResponse,
)
from app.schemas.node_health_mqtt import NodeHealthCheckRequest, NodeHealthCheckResponse
from app.services.monitoring_mqtt import publish_monitoring_configure
from app.services.node_health_mqtt import perform_node_health_check
from app.services.node_notification_mqtt import normalize_mac_key

router = APIRouter()


class MqttPublishRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=512)
    payload: dict = Field(default_factory=dict)
    qos: int = Field(default=1, ge=0, le=2)


class MqttPublishResponse(BaseModel):
    topic: str
    ok: bool


def _require_mqtt_ready() -> None:
    if not settings.MQTT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MQTT is disabled",
        )
    if not mqtt_bus.is_mqtt_connected():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MQTT client not connected",
        )


def _ensure_nilo_topic(topic: str) -> str:
    t = topic.strip()
    if not t.startswith("nilo/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Topic must start with nilo/",
        )
    return t


def _broker_host_for_hints() -> str:
    host = (settings.MQTT_PUBLIC_BROKER_HOST or "").strip()
    return host or "<IP-o-host-del-proxy-MQTT>"


def _publish_payload(topic: str, payload: dict, *, qos: int) -> None:
    try:
        mqtt_bus.publish_json(topic, payload, qos=qos)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post("/publish", response_model=MqttPublishResponse)
async def publish_mqtt_message(
    body: MqttPublishRequest,
    _: User = Depends(require_staff),
) -> MqttPublishResponse:
    _require_mqtt_ready()
    topic = _ensure_nilo_topic(body.topic)
    _publish_payload(topic, body.payload, qos=body.qos)
    return MqttPublishResponse(topic=topic, ok=True)


@router.get("/lab/hints", response_model=MqttLabHints)
async def mqtt_lab_hints(_: User = Depends(require_staff)) -> MqttLabHints:
    host = _broker_host_for_hints()
    port = settings.MQTT_PORT
    user = settings.MQTT_USER
    prefix = settings.MQTT_INBOX_TOPIC_PREFIX.rstrip("/")
    default_topic = settings.MQTT_LAB_DEFAULT_TOPIC
    return MqttLabHints(
        broker_port=port,
        test_topic_prefix=settings.MQTT_INBOX_TOPIC_PREFIX,
        default_test_topic=default_topic,
        node_events_topic_pattern="nilo/nodes/{mac}/events",
        user=user,
        connected=mqtt_bus.is_mqtt_connected(),
        subscribe_cli=(
            f"mosquitto_sub -h {host} -p {port} -u {user} -P '<contraseña>' "
            f"-t '{prefix}/#' -v"
        ),
        publish_cli=(
            f"mosquitto_pub -h {host} -p {port} -u {user} -P '<contraseña>' "
            f"-t '{default_topic}' -m 'hola-desde-tu-pc'"
        ),
        note_es=(
            "La web publica vía API (cliente MQTT del backend). "
            "Para probar desde tu PC usa el puerto 1883 del host nginx (no HTTPS). "
            "La bandeja de la web muestra mensajes en topics nilo/test/* recibidos por el broker."
        ),
    )


@router.get("/inbox", response_model=MqttInboxResponse)
async def mqtt_inbox(
    since: datetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(require_staff),
) -> MqttInboxResponse:
    items = mqtt_bus.list_inbox(since=since, limit=limit)
    return MqttInboxResponse(
        items=[
            MqttInboxItem(
                id=i.id,
                topic=i.topic,
                payload=i.payload,
                received_at=i.received_at,
            )
            for i in items
        ],
        connected=mqtt_bus.is_mqtt_connected(),
    )


@router.post("/lab/publish", response_model=MqttPublishResponse)
async def mqtt_lab_publish(
    body: MqttTestPublishRequest,
    _: User = Depends(require_staff),
) -> MqttPublishResponse:
    """Publicar prueba: payload JSON libre o campo message (string)."""
    _require_mqtt_ready()
    topic = _ensure_nilo_topic(body.topic)
    if body.payload is not None:
        payload = body.payload
    elif body.message is not None:
        payload = {"message": body.message, "source": "nilo-web-lab"}
    else:
        payload = {"source": "nilo-web-lab"}
    _publish_payload(topic, payload, qos=body.qos)
    return MqttPublishResponse(topic=topic, ok=True)


@router.post("/lab/simulate-node-notification", response_model=MqttPublishResponse)
async def mqtt_simulate_node_notification(
    body: MqttSimulateNodeNotificationRequest,
    _: User = Depends(require_staff),
) -> MqttPublishResponse:
    """Publica en nilo/nodes/{mac}/events (misma ruta que nilo-node)."""
    _require_mqtt_ready()
    mac = normalize_mac_key(body.mac_address)
    topic = f"nilo/nodes/{mac}/events"
    payload = {
        "code": body.code,
        "message": body.message,
        "trace": body.trace,
        "meta": body.meta,
        "mac_address": mac,
    }
    _publish_payload(topic, payload, qos=body.qos)
    return MqttPublishResponse(topic=topic, ok=True)


@router.post(
    "/commands/monitoring-configure",
    response_model=MonitoringConfigureMqttResponse,
)
async def mqtt_monitoring_configure(
    body: MonitoringConfigureMqttBody,
    _: User = Depends(require_staff),
) -> MonitoringConfigureMqttResponse:
    """Publica `monitoring.configure` en `nilo/commands/{node_short_id}` (NILO-Node)."""
    _require_mqtt_ready()
    try:
        topic, short, payload = await publish_monitoring_configure(
            body,
            topic_template=settings.MQTT_COMMANDS_TOPIC_TEMPLATE,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    return MonitoringConfigureMqttResponse(
        topic=topic,
        ok=True,
        node_short_id=short,
        payload=payload,
    )


@router.post(
    "/commands/node-health-check",
    response_model=NodeHealthCheckResponse,
)
async def mqtt_node_health_check(
    body: NodeHealthCheckRequest,
    _: User = Depends(require_staff),
) -> NodeHealthCheckResponse:
    """Ping MQTT al nodo; resumen de cámara/micrófonos (comprobar conexión)."""
    _require_mqtt_ready()
    return await perform_node_health_check(body)