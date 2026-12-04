"""Consulta de notificaciones MQTT recibidas desde nilo-node."""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_current_user
from app.domain.node_notification_codes import (
    NODE_NOTIFICATION_CATALOG,
    NodeNotificationCode,
)
from app.models.node_notification import NodeNotification
from app.models.user import User
from app.schemas.node_notification import NodeNotificationCodeOut, NodeNotificationOut

router = APIRouter()


@router.get("/codes", response_model=list[NodeNotificationCodeOut])
async def list_notification_codes(
    _: User = Depends(get_current_user),
) -> list[NodeNotificationCodeOut]:
    """Catálogo de códigos conocidos (i18n y severidad para UI)."""
    return [
        NodeNotificationCodeOut(
            code=item.value,
            title_es=NODE_NOTIFICATION_CATALOG[item]["title_es"],
            severity=NODE_NOTIFICATION_CATALOG[item]["severity"],
        )
        for item in NodeNotificationCode
    ]


@router.get("", response_model=list[NodeNotificationOut])
async def list_node_notifications(
    skip: int = 0,
    limit: int = Query(50, le=200),
    node_id: PydanticObjectId | None = None,
    mac_address: str | None = None,
    code: str | None = None,
    recognized_only: bool | None = None,
    _: User = Depends(get_current_user),
) -> list[NodeNotification]:
    conditions = []
    if node_id is not None:
        conditions.append(NodeNotification.node_id == node_id)
    if mac_address is not None:
        conditions.append(NodeNotification.mac_address == mac_address)
    if code is not None:
        conditions.append(NodeNotification.code == code)
    if recognized_only is True:
        conditions.append(NodeNotification.recognized == True)  # noqa: E712
    query = (
        NodeNotification.find(*conditions)
        if conditions
        else NodeNotification.find()
    )
    return (
        await query.sort(-NodeNotification.received_at)
        .skip(skip)
        .limit(limit)
        .to_list()
    )


@router.get("/{notification_id}", response_model=NodeNotificationOut)
async def get_node_notification(
    notification_id: PydanticObjectId,
    _: User = Depends(get_current_user),
) -> NodeNotification:
    doc = await NodeNotification.get(notification_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return doc