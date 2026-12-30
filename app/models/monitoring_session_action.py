"""Registro de una acción durante una sesión de monitorización."""

from datetime import datetime

from beanie import Document, Indexed, PydanticObjectId

from app.models.base import TimestampMixin
from pymongo import ASCENDING, IndexModel


class MonitoringSessionAction(Document, TimestampMixin):
    session_id: Indexed(PydanticObjectId)  # type: ignore[valid-type]
    patient_id: Indexed(PydanticObjectId)  # type: ignore[valid-type]
    node_id: PydanticObjectId | None = None
    action_type_code: int
    started_at: datetime
    ended_at: datetime | None = None
    comments: str | None = None
    recorded_by: PydanticObjectId | None = None

    @property
    def action_type_id(self) -> int:
        return self.action_type_code

    class Settings:
        name = "monitoring_session_actions"
        indexes = [
            IndexModel([("session_id", ASCENDING), ("started_at", ASCENDING)]),
            IndexModel([("patient_id", ASCENDING), ("started_at", ASCENDING)]),
            IndexModel([("action_type_code", ASCENDING)]),
        ]