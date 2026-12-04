"""Schemas para notificaciones nilo-node (MQTT)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from beanie import PydanticObjectId
from pydantic import BaseModel, ConfigDict, Field


class NodeNotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: PydanticObjectId
    code: str
    recognized: bool
    node_id: PydanticObjectId | None
    mac_address: str | None
    message: str | None
    trace: str | dict[str, Any] | list[Any] | None
    meta: dict[str, Any]
    mqtt_topic: str
    payload: dict[str, Any]
    occurred_at: datetime | None
    received_at: datetime
    created_at: datetime


class NodeNotificationCodeOut(BaseModel):
    code: str
    title_es: str
    severity: str


class NodeNotificationIngress(BaseModel):
    """Payload JSON que publica nilo-node (referencia para integradores)."""

    code: str = Field(
        ...,
        description="Código estable, p. ej. nas.video_registered",
        examples=["nas.video_registered"],
    )
    message: str | None = Field(
        default=None,
        description="Texto corto legible",
    )
    trace: str | dict[str, Any] | list[Any] | None = Field(
        default=None,
        description="Detalle técnico, stack o contexto",
    )
    occurred_at: datetime | None = Field(
        default=None,
        description="Instante del hecho en el nodo (UTC ISO-8601)",
    )
    meta: dict[str, Any] = Field(
        default_factory=dict,
        description="Campos extra según código (ruta NAS, session_id, etc.)",
    )
    mac_address: str | None = Field(
        default=None,
        description="Opcional si el topic ya identifica el nodo",
    )