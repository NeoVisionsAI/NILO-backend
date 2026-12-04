"""Ingesta MQTT de notificaciones nilo-node."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

from beanie import PydanticObjectId
from pydantic import ValidationError

from app.domain.node_notification_codes import is_known_code
from app.models.base import utcnow
from app.models.node import Node
from app.models.node_notification import NodeNotification
from app.schemas.node_notification import NodeNotificationIngress

logger = logging.getLogger("nilo.mqtt.notifications")

_MAC_TOPIC_RE = re.compile(
    r"^nilo/nodes/(?P<mac>[^/]+)/events$",
    re.IGNORECASE,
)


def normalize_mac_key(value: str) -> str:
    """Clave comparable (topic o payload)."""
    v = value.strip().lower()
    if re.fullmatch(r"[0-9a-f]{12}", v):
        pairs = [v[i : i + 2] for i in range(0, 12, 2)]
        return ":".join(pairs)
    return v.replace("-", ":")


async def resolve_node_mac(mac_key: str | None) -> tuple[PydanticObjectId | None, str | None]:
    if not mac_key:
        return None, None
    normalized = normalize_mac_key(mac_key)
    node = await Node.find_one(Node.mac_address == normalized)
    if node is None and normalized != mac_key:
        node = await Node.find_one(Node.mac_address == mac_key.strip())
    if node is None:
        return None, normalized
    return node.id, node.mac_address


def mac_from_topic(topic: str) -> str | None:
    match = _MAC_TOPIC_RE.match(topic.strip())
    if not match:
        return None
    return normalize_mac_key(match.group("mac"))


def parse_occurred_at(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


async def ingest_node_notification(topic: str, raw_payload: str) -> None:
    try:
        data = json.loads(raw_payload)
    except json.JSONDecodeError:
        logger.warning("MQTT notification invalid JSON topic=%s", topic)
        doc = NodeNotification(
            code="payload.invalid_json",
            recognized=False,
            mqtt_topic=topic,
            payload={"raw": raw_payload[:4000]},
            received_at=utcnow(),
        )
        await doc.insert()
        return

    if not isinstance(data, dict):
        logger.warning("MQTT notification JSON not object topic=%s", topic)
        return

    topic_mac = mac_from_topic(topic)
    try:
        body = NodeNotificationIngress.model_validate(data)
    except ValidationError as exc:
        logger.warning("MQTT notification schema error topic=%s %s", topic, exc)
        code = str(data.get("code") or "payload.invalid_schema")
        doc = NodeNotification(
            code=code,
            recognized=is_known_code(code),
            mac_address=topic_mac or _mac_from_payload(data),
            message=str(data.get("message")) if data.get("message") is not None else None,
            mqtt_topic=topic,
            payload=data,
            received_at=utcnow(),
        )
        await doc.insert()
        return

    mac_key = body.mac_address or topic_mac
    node_id, mac_address = await resolve_node_mac(mac_key)

    doc = NodeNotification(
        code=body.code,
        recognized=is_known_code(body.code),
        node_id=node_id,
        mac_address=mac_address or (normalize_mac_key(mac_key) if mac_key else None),
        message=body.message,
        trace=body.trace,
        meta=body.meta,
        mqtt_topic=topic,
        payload=data,
        occurred_at=body.occurred_at or parse_occurred_at(data.get("occurred_at")),
        received_at=utcnow(),
    )
    await doc.insert()
    logger.info(
        "Node notification stored code=%s node_id=%s topic=%s",
        doc.code,
        doc.node_id,
        topic,
    )


def _mac_from_payload(data: dict[str, Any]) -> str | None:
    raw = data.get("mac_address") or data.get("mac")
    if raw is None:
        return None
    return normalize_mac_key(str(raw))