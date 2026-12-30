"""MQTT node.health.check — ping con respuesta del nilo-node."""

from __future__ import annotations

from typing import Any

from beanie import PydanticObjectId
from pydantic import BaseModel, Field


class NodeHealthCheckRequest(BaseModel):
    node_id: PydanticObjectId | None = None
    node_short_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=8,
        description="8 hex del UUID dispositivo",
    )
    device_uuid: str | None = None
    token: str | None = Field(
        default=None,
        description="NILO_LOCAL_API_TOKEN si el nodo exige token en comandos",
    )
    timeout_sec: float = Field(default=8.0, ge=2.0, le=30.0)
    include_devices: bool = True


class NodeDeviceSummary(BaseModel):
    camera_connected: bool | None = None
    microphone_count: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class NodeHealthCheckResponse(BaseModel):
    """Resultado para el frontend (comprobar conexión / pre-monitorización)."""

    ok: bool = Field(description="El nodo respondió dentro del timeout")
    alive: bool = Field(description="El nodo indica que está operativo")
    ready_for_monitoring: bool = Field(
        description="Sin issues bloqueantes reportados por el nodo"
    )
    node_id: PydanticObjectId | None = None
    node_short_id: str
    request_id: str
    command_topic: str
    response_topic: str | None = None
    summary: str | None = None
    devices: NodeDeviceSummary | None = None
    issues: list[str] = Field(default_factory=list)
    elapsed_ms: float
    raw: dict[str, Any] | None = None