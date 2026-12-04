"""MQTT laboratorio (UI admin / pruebas)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class MqttInboxItem(BaseModel):
    id: str
    topic: str
    payload: str
    received_at: datetime


class MqttInboxResponse(BaseModel):
    items: list[MqttInboxItem]
    connected: bool


class MqttLabHints(BaseModel):
    broker_port: int
    test_topic_prefix: str
    default_test_topic: str
    node_events_topic_pattern: str
    user: str
    connected: bool
    subscribe_cli: str
    publish_cli: str
    note_es: str


class MqttTestPublishRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=512)
    message: str | None = None
    payload: dict[str, Any] | None = None
    qos: int = Field(default=1, ge=0, le=2)


class MqttSimulateNodeNotificationRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=128)
    mac_address: str = Field(..., min_length=1, max_length=64)
    message: str | None = None
    trace: str | dict[str, Any] | list[Any] | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    qos: int = Field(default=1, ge=0, le=2)