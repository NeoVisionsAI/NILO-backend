"""Acciones rápidas en sesión de monitorización."""

from __future__ import annotations

from datetime import datetime

from beanie import PydanticObjectId
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.base import ensure_utc
from app.models.monitoring_action_type import ActionTypeLabels


class MonitoringActionTypeOut(BaseModel):
    id: int = Field(description="Código estable del tipo (1…53)")
    name: str
    description: str
    is_other: bool = False
    is_active: bool = True


class MonitoringActionTypeAdminOut(BaseModel):
    code: int
    labels: dict[str, ActionTypeLabels]
    is_active: bool
    is_other: bool


class MonitoringActionTypeCreate(BaseModel):
    code: int = Field(ge=1)
    labels: dict[str, ActionTypeLabels] = Field(
        min_length=1,
        description="Al menos un idioma, p. ej. es y en",
    )
    is_other: bool = False


class MonitoringActionTypeUpdate(BaseModel):
    labels: dict[str, ActionTypeLabels] | None = None
    is_active: bool | None = None


class MonitoringSessionActionCreate(BaseModel):
    session_id: PydanticObjectId
    patient_id: PydanticObjectId
    action_type_id: int = Field(description="code del catálogo")
    started_at: datetime
    ended_at: datetime | None = None
    comments: str | None = None
    node_id: PydanticObjectId | None = None

    @model_validator(mode="after")
    def validate_times(self) -> MonitoringSessionActionCreate:
        start = ensure_utc(self.started_at)
        end = ensure_utc(self.ended_at) if self.ended_at is not None else None
        if end is not None and end < start:
            raise ValueError("ended_at must be after started_at")
        self.started_at = start
        self.ended_at = end
        return self


class MonitoringSessionActionUpdate(BaseModel):
    action_type_id: int | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    comments: str | None = None

    @model_validator(mode="after")
    def validate_times(self) -> MonitoringSessionActionUpdate:
        if self.started_at is not None:
            self.started_at = ensure_utc(self.started_at)
        if self.ended_at is not None:
            self.ended_at = ensure_utc(self.ended_at)
        if (
            self.started_at is not None
            and self.ended_at is not None
            and self.ended_at < self.started_at
        ):
            raise ValueError("ended_at must be after started_at")
        return self


class MonitoringSessionActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: PydanticObjectId
    session_id: PydanticObjectId
    patient_id: PydanticObjectId
    node_id: PydanticObjectId | None = None
    action_type_id: int
    started_at: datetime
    ended_at: datetime | None = None
    comments: str | None = None
    recorded_by: PydanticObjectId | None = None
    created_at: datetime
    updated_at: datetime