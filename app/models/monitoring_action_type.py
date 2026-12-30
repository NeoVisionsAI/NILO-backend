"""Catálogo de tipos de acción clínica (multiidioma)."""

from beanie import Document
from pydantic import BaseModel, Field
from pymongo import ASCENDING, IndexModel


class ActionTypeLabels(BaseModel):
    name: str
    description: str


class MonitoringActionType(Document):
    """Tipo predefinido (code estable 1…n). ``labels`` keyed by ISO 639-1 (es, en, …)."""

    code: int
    labels: dict[str, ActionTypeLabels] = Field(default_factory=dict)
    is_active: bool = True
    is_other: bool = False

    class Settings:
        name = "monitoring_action_types"
        indexes = [
            IndexModel([("code", ASCENDING)], unique=True),
            IndexModel([("is_active", ASCENDING)]),
        ]