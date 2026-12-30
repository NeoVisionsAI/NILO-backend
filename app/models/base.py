"""Common building blocks for Beanie documents."""

from datetime import datetime, timezone

from pydantic import Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    """Comparar y persistir datetimes sin mezclar naive/aware."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TimestampMixin:
    """Mixin adding created/updated timestamps to a document."""

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
