"""MQTT monitoring.configure hacia NILO-Node."""

from __future__ import annotations

from typing import Any, Literal

from beanie import PydanticObjectId
from pydantic import BaseModel, Field, model_validator


class MonitoringScheduleWindow(BaseModel):
    start: str = "08:00"
    end: str = "20:00"


class MonitoringWeeklyRule(BaseModel):
    days: list[str] = Field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri"])
    windows: list[MonitoringScheduleWindow] = Field(default_factory=list)


class MonitoringSchedule(BaseModel):
    mode: Literal["always", "weekly"] = "weekly"
    rules: list[MonitoringWeeklyRule] = Field(default_factory=list)


class MonitoringSourceToggle(BaseModel):
    enabled: bool = True


class MonitoringIntervalInfo(BaseModel):
    source: str
    every_sec: int | None = None
    label: str | None = None


class MonitoringConfigureMqttBody(BaseModel):
    """Cuerpo publicado en nilo/commands/{node_short_id} (acción en la raíz del JSON)."""

    node_id: PydanticObjectId | None = Field(
        default=None,
        description="Nodo en Mongo; si falta node_short_id/device_uuid, usa telemetry.node_id",
    )
    node_short_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=8,
        description="8 hex (sufijo topic MQTT); prioridad sobre device_uuid",
    )
    device_uuid: str | None = Field(
        default=None,
        description="UUID nilo-node.config.node.id — se deriva node_short_id",
    )
    token: str | None = Field(
        default=None,
        description="Si el nodo tiene mqtt.require_message_token (NILO_LOCAL_API_TOKEN)",
    )
    request_id: str | None = None
    enabled: bool
    session_id: str | None = None
    patient_id: str | None = None
    chunk_duration_sec: int | None = Field(default=None, ge=30, le=86400)
    timezone: str | None = "Europe/Madrid"
    schedule: MonitoringSchedule | None = None
    sources: dict[str, MonitoringSourceToggle] | None = None
    intervals: list[MonitoringIntervalInfo] | None = None
    qos: int = Field(default=1, ge=0, le=2)

    @model_validator(mode="after")
    def require_session_when_enabled(self) -> MonitoringConfigureMqttBody:
        if self.enabled and not self.session_id:
            raise ValueError("session_id is required when enabled is true")
        return self

    def to_mqtt_payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "action": "monitoring.configure",
            "enabled": self.enabled,
        }
        if self.request_id is not None:
            data["request_id"] = self.request_id
        if self.token is not None:
            data["token"] = self.token
        if self.session_id is not None:
            data["session_id"] = self.session_id
        if self.patient_id is not None:
            data["patient_id"] = self.patient_id
        if self.chunk_duration_sec is not None:
            data["chunk_duration_sec"] = self.chunk_duration_sec
        if self.timezone is not None:
            data["timezone"] = self.timezone
        if self.schedule is not None:
            data["schedule"] = self.schedule.model_dump()
        if self.sources is not None:
            data["sources"] = {k: v.model_dump() for k, v in self.sources.items()}
        if self.intervals is not None:
            data["intervals"] = [i.model_dump(exclude_none=True) for i in self.intervals]
        return data


class MonitoringConfigureMqttResponse(BaseModel):
    topic: str
    ok: bool
    node_short_id: str
    payload: dict[str, Any]