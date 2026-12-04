"""Publish MQTT commands (staff)."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import require_staff
from app.core.config import settings
from app.models.user import User
from app.services import mqtt_bus

router = APIRouter()


class MqttPublishRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=512)
    payload: dict = Field(default_factory=dict)
    qos: int = Field(default=1, ge=0, le=2)


class MqttPublishResponse(BaseModel):
    topic: str
    ok: bool


@router.post("/publish", response_model=MqttPublishResponse)
async def publish_mqtt_message(
    body: MqttPublishRequest,
    _: User = Depends(require_staff),
) -> MqttPublishResponse:
    if not settings.MQTT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MQTT is disabled",
        )
    if not mqtt_bus.is_mqtt_connected():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MQTT client not connected",
        )
    if not body.topic.startswith("nilo/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Topic must start with nilo/",
        )
    try:
        mqtt_bus.publish_json(body.topic, body.payload, qos=body.qos)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    return MqttPublishResponse(topic=body.topic, ok=True)