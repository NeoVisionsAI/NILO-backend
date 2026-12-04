"""Notificación MQTT recibida desde nilo-node."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from beanie import Document, Indexed, PydanticObjectId
from pymongo import ASCENDING, DESCENDING, IndexModel

from app.models.base import TimestampMixin


class NodeNotification(Document, TimestampMixin):
    """Evento ligero publicado por nilo-node (persistido al llegar por MQTT)."""

    code: Indexed(str)  # type: ignore[valid-type]
    recognized: bool = False

    node_id: PydanticObjectId | None = None
    mac_address: str | None = None

    message: str | None = None
    trace: str | dict[str, Any] | list[Any] | None = None
    meta: dict[str, Any] = {}

    mqtt_topic: str
    payload: dict[str, Any] = {}

    occurred_at: datetime | None = None
    received_at: datetime

    class Settings:
        name = "node_notifications"
        validate_on_save = True
        indexes = [
            IndexModel([("received_at", DESCENDING)]),
            IndexModel([("node_id", ASCENDING), ("received_at", DESCENDING)]),
            IndexModel([("mac_address", ASCENDING), ("received_at", DESCENDING)]),
            IndexModel([("code", ASCENDING), ("received_at", DESCENDING)]),
        ]