"""Ping MQTT al nodo y esperar resumen de estado (cámara, micrófonos, …)."""

from __future__ import annotations

import time
import uuid
from typing import Any

from beanie import PydanticObjectId
from fastapi import HTTPException, status

from app.core.config import settings
from app.domain.node_mqtt_topics import (
    command_responses_topic_for_mac,
    commands_topic_for_short_id,
)
from app.models.node import Node
from app.schemas.node_health_mqtt import (
    NodeDeviceSummary,
    NodeHealthCheckRequest,
    NodeHealthCheckResponse,
)
from app.services import mqtt_bus
from app.services.monitoring_mqtt import (
    _optional_mqtt_token,
    get_node_or_404,
    resolve_node_short_id,
)
from app.schemas.monitoring_mqtt import MonitoringConfigureMqttBody


def _parse_devices(raw: dict[str, Any] | None) -> NodeDeviceSummary | None:
    if not raw or not isinstance(raw, dict):
        return None
    camera = raw.get("camera")
    camera_connected: bool | None = None
    if isinstance(camera, dict):
        camera_connected = camera.get("connected")
        if camera_connected is None:
            camera_connected = camera.get("ok")
    elif isinstance(camera, bool):
        camera_connected = camera

    mic_count: int | None = None
    mics = raw.get("microphones")
    if isinstance(mics, dict):
        count = mics.get("count")
        if isinstance(count, int):
            mic_count = count
    elif isinstance(mics, int):
        mic_count = mics

    extra = {k: v for k, v in raw.items() if k not in ("camera", "microphones")}
    if camera_connected is None and mic_count is None and not extra:
        return None
    return NodeDeviceSummary(
        camera_connected=camera_connected,
        microphone_count=mic_count,
        extra=extra,
    )


def _issues_from_payload(data: dict[str, Any]) -> list[str]:
    issues = data.get("issues")
    if isinstance(issues, list):
        return [str(i) for i in issues if str(i).strip()]
    if data.get("ok") is False and data.get("message"):
        return [str(data["message"])]
    return []


def _alive_from_payload(data: dict[str, Any]) -> bool:
    if "alive" in data:
        return bool(data["alive"])
    if "ok" in data:
        return bool(data["ok"])
    return True


def _ready_for_monitoring(alive: bool, issues: list[str], data: dict[str, Any]) -> bool:
    if not alive:
        return False
    if data.get("ready_for_monitoring") is False:
        return False
    if issues:
        if data.get("blocking_issues") is False:
            return True
        return False
    return True


async def _resolve_node_and_short(
    body: NodeHealthCheckRequest,
) -> tuple[Node | None, str]:
    stub = MonitoringConfigureMqttBody(
        node_id=body.node_id,
        node_short_id=body.node_short_id,
        device_uuid=body.device_uuid,
        enabled=False,
        session_id="health-check-stub",
    )
    short, node = await resolve_node_short_id(stub)
    if body.node_id is not None and node is None:
        node = await get_node_or_404(body.node_id)
    return node, short


async def perform_node_health_check(
    body: NodeHealthCheckRequest,
) -> NodeHealthCheckResponse:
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

    node, short = await _resolve_node_and_short(body)
    request_id = str(uuid.uuid4())
    topic = commands_topic_for_short_id(
        short, template=settings.MQTT_COMMANDS_TOPIC_TEMPLATE
    )
    response_topic: str | None = None
    if node is not None:
        response_topic = command_responses_topic_for_mac(node.mac_address)

    payload: dict[str, Any] = {
        "action": "node.health.check",
        "request_id": request_id,
        "include_devices": body.include_devices,
    }
    tok = _optional_mqtt_token(body.token)
    if tok:
        payload["token"] = tok

    timeout = body.timeout_sec or settings.MQTT_NODE_HEALTH_TIMEOUT_SEC
    started = time.perf_counter()
    try:
        mqtt_bus.publish_json(topic, payload, qos=1)
        raw = await mqtt_bus.wait_for_response(request_id, timeout_sec=timeout)
    except TimeoutError:
        elapsed = (time.perf_counter() - started) * 1000
        return NodeHealthCheckResponse(
            ok=False,
            alive=False,
            ready_for_monitoring=False,
            node_id=node.id if node else body.node_id,
            node_short_id=short,
            request_id=request_id,
            command_topic=topic,
            response_topic=response_topic,
            summary="Sin respuesta del nodo en el tiempo límite",
            issues=["timeout"],
            elapsed_ms=round(elapsed, 2),
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    elapsed = (time.perf_counter() - started) * 1000
    issues = _issues_from_payload(raw)
    alive = _alive_from_payload(raw)
    ready = _ready_for_monitoring(alive, issues, raw)
    devices = _parse_devices(raw.get("devices") if isinstance(raw.get("devices"), dict) else None)
    summary = raw.get("summary")
    if summary is None:
        parts: list[str] = []
        if devices and devices.camera_connected is not None:
            parts.append(
                "Cámara conectada" if devices.camera_connected else "Cámara no detectada"
            )
        if devices and devices.microphone_count is not None:
            parts.append(f"{devices.microphone_count} micrófono(s)")
        summary = ", ".join(parts) if parts else None

    return NodeHealthCheckResponse(
        ok=True,
        alive=alive,
        ready_for_monitoring=ready,
        node_id=node.id if node else body.node_id,
        node_short_id=short,
        request_id=request_id,
        command_topic=topic,
        response_topic=raw.get("topic") or response_topic,
        summary=str(summary) if summary else None,
        devices=devices,
        issues=issues,
        elapsed_ms=round(elapsed, 2),
        raw=raw,
    )


async def require_node_ready_for_monitoring(node_id: PydanticObjectId) -> NodeHealthCheckResponse:
    """Usado antes de activar monitorización."""
    result = await perform_node_health_check(
        NodeHealthCheckRequest(
            node_id=node_id,
            timeout_sec=settings.MQTT_NODE_HEALTH_TIMEOUT_SEC,
        )
    )
    if not result.ok or not result.ready_for_monitoring:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "node_not_ready",
                "message": (
                    "El nodo no responde o no está listo para monitorizar. "
                    "Comprueba conexión MQTT y hardware."
                ),
                "health": result.model_dump(),
            },
        )
    return result