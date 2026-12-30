"""Publicar monitoring.configure vía MQTT a un NILO-Node."""

from __future__ import annotations

import uuid

from beanie import PydanticObjectId
from fastapi import HTTPException, status

from app.core.config import settings
from app.domain.node_mqtt_topics import (
    commands_topic_for_short_id,
    node_short_id_from_device_uuid,
)
from app.models.node import Node
from app.models.monitoring_session import MonitoringSession
from app.schemas.monitoring_mqtt import (
    MonitoringConfigureMqttBody,
    MonitoringSchedule,
)
from app.services import mqtt_bus


async def short_id_for_node(node: Node) -> str:
    raw = node.telemetry.get("node_id") or node.telemetry.get("device_uuid")
    if raw:
        return node_short_id_from_device_uuid(str(raw))
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=(
            "Node has no telemetry.node_id (nilo-node device UUID). "
            "Send heartbeat with telemetry.node_id or use node_short_id explicitly."
        ),
    )


async def get_node_or_404(node_id: PydanticObjectId) -> Node:
    node = await Node.get(node_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    return node


def _optional_mqtt_token(token: str | None) -> str | None:
    if token:
        return token
    cfg = (settings.MQTT_NODE_MESSAGE_TOKEN or "").strip()
    return cfg or None


async def publish_monitoring_for_session(
    *,
    node: Node,
    session: MonitoringSession,
    patient_id: PydanticObjectId,
    enabled: bool,
    token: str | None = None,
) -> tuple[str, str, dict]:
    short = await short_id_for_node(node)
    body = MonitoringConfigureMqttBody(
        node_id=node.id,
        node_short_id=short,
        enabled=enabled,
        session_id=str(session.id),
        patient_id=str(patient_id),
        chunk_duration_sec=settings.DEFAULT_VIDEO_CHUNK_SECONDS,
        timezone="Europe/Madrid",
        schedule=MonitoringSchedule(mode="always"),
        token=_optional_mqtt_token(token),
        request_id=str(uuid.uuid4()),
    )
    return await publish_monitoring_configure(
        body,
        topic_template=settings.MQTT_COMMANDS_TOPIC_TEMPLATE,
    )


async def resolve_node_short_id(body: MonitoringConfigureMqttBody) -> tuple[str, Node | None]:
    if body.node_short_id:
        short = body.node_short_id.strip().lower()
        node = None
        if body.node_id is not None:
            node = await Node.get(body.node_id)
        return short, node

    if body.device_uuid:
        return node_short_id_from_device_uuid(body.device_uuid), None

    if body.node_id is not None:
        node = await Node.get(body.node_id)
        if node is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
        raw = node.telemetry.get("node_id") or node.telemetry.get("device_uuid")
        if raw:
            return node_short_id_from_device_uuid(str(raw)), node
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Provide node_short_id, device_uuid, or register nilo-node UUID in node.telemetry.node_id"
            ),
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="node_short_id, device_uuid, or node_id required",
    )


async def publish_monitoring_configure(
    body: MonitoringConfigureMqttBody,
    *,
    topic_template: str,
) -> tuple[str, str, dict]:
    short, _node = await resolve_node_short_id(body)
    try:
        topic = commands_topic_for_short_id(short, template=topic_template)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    payload = body.to_mqtt_payload()
    mqtt_bus.publish_json(topic, payload, qos=body.qos)
    return topic, short, payload