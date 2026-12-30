"""Node management endpoints.

A node is a physical device other monitoring devices connect to. Reading is
available to any authenticated user; creating/updating/deleting requires staff
(clinician or root). Root-specific CRUD/search lives under ``/admin/nodes``.

Nodes report live telemetry via ``POST /nodes/heartbeat`` (MAC + access password,
or ``Authorization: Bearer nilo_nk_…``).
"""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import (
    get_bearer_token,
    get_current_user,
    require_node_api_key,
    require_staff,
)
from app.schemas.node_health_mqtt import NodeHealthCheckRequest, NodeHealthCheckResponse
from app.services.node_health_mqtt import perform_node_health_check
from app.models.base import utcnow
from app.models.node import Node
from app.models.user import User
from app.schemas.node import (
    NodeCreate,
    NodeHeartbeat,
    NodeOut,
    NodeUpdate,
    NodeWithApiKeyOut,
    node_with_api_key_out,
)
from app.services.node_api_key import (
    assign_new_api_key,
    authenticate_node_api_key,
    is_node_api_key_token,
)
from app.services.node_auth import apply_access_password, authenticate_node, normalize_mac
from app.services.node_provision import insert_node_with_api_key

router = APIRouter()


async def _apply_heartbeat(node: Node, payload: NodeHeartbeat) -> Node:
    now = utcnow()

    if payload.private_ip is not None:
        node.private_ip = payload.private_ip
    if payload.public_ip is not None:
        if payload.public_ip != node.public_ip:
            node.last_update_ddns = now
        node.public_ip = payload.public_ip
    if payload.ddns is not None:
        if payload.ddns != node.ddns:
            node.last_update_ddns = now
        node.ddns = payload.ddns
    if payload.uptime_seconds is not None:
        node.uptime_seconds = payload.uptime_seconds
    if payload.ssh_enabled is not None:
        node.ssh_enabled = payload.ssh_enabled
    if payload.bluetooth_enabled is not None:
        node.bluetooth_enabled = payload.bluetooth_enabled
    if payload.wifi_enabled is not None:
        node.wifi_enabled = payload.wifi_enabled
    if payload.wired_enabled is not None:
        node.wired_enabled = payload.wired_enabled
    if payload.telemetry:
        node.telemetry = {**node.telemetry, **payload.telemetry}

    node.last_heartbeat = now
    node.last_update = now
    node.updated_at = now
    await node.save()
    return node


@router.post("/heartbeat", response_model=NodeOut)
async def node_heartbeat(
    payload: NodeHeartbeat,
    bearer: str | None = Depends(get_bearer_token),
) -> Node:
    """Periodic update from nilo-node (DDNS, uptime, SSH flag, etc.)."""
    if bearer and is_node_api_key_token(bearer):
        node = await authenticate_node_api_key(bearer)
        if normalize_mac(payload.mac_address) != normalize_mac(node.mac_address):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="mac_address does not match API key node",
            )
    else:
        node = await authenticate_node(payload.mac_address, payload.access_password)
    return await _apply_heartbeat(node, payload)


@router.get("/me", response_model=NodeOut)
async def get_authenticated_node(node: Node = Depends(require_node_api_key)) -> Node:
    """Verify node API key and return node metadata (for nilo-node config)."""
    return node


@router.post("/{node_id}/health-check", response_model=NodeHealthCheckResponse)
async def node_health_check(
    node_id: PydanticObjectId,
    include_devices: bool = True,
    timeout_sec: float = 8.0,
    _: User = Depends(require_staff),
) -> NodeHealthCheckResponse:
    """Comprobar que el nodo responde por MQTT antes de monitorizar."""
    return await perform_node_health_check(
        NodeHealthCheckRequest(
            node_id=node_id,
            include_devices=include_devices,
            timeout_sec=timeout_sec,
        )
    )


@router.post(
    "",
    response_model=NodeWithApiKeyOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_node(
    payload: NodeCreate, _: User = Depends(require_staff)
) -> NodeWithApiKeyOut:
    existing = await Node.find_one(Node.mac_address == payload.mac_address)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A node with this MAC address already exists",
        )
    data = payload.model_dump()
    password = data.pop("access_password", None)
    node = Node(**data)
    api_key = await insert_node_with_api_key(node, password)
    return node_with_api_key_out(node, api_key)


@router.get("", response_model=list[NodeOut])
async def list_nodes(
    skip: int = 0,
    limit: int = 100,
    _: User = Depends(get_current_user),
) -> list[Node]:
    return await Node.find_all().skip(skip).limit(limit).to_list()


@router.get("/{node_id}", response_model=NodeOut)
async def get_node(
    node_id: PydanticObjectId, _: User = Depends(get_current_user)
) -> Node:
    node = await Node.get(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")
    return node


@router.patch("/{node_id}", response_model=NodeOut)
async def update_node(
    node_id: PydanticObjectId,
    payload: NodeUpdate,
    _: User = Depends(require_staff),
) -> Node:
    node = await Node.get(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")

    data = payload.model_dump(exclude_unset=True)
    password = data.pop("access_password", None)
    new_mac = data.get("mac_address")
    if new_mac is not None and new_mac != node.mac_address:
        other = await Node.find_one(Node.mac_address == new_mac)
        if other is not None and other.id != node.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A node with this MAC address already exists",
            )

    for key, value in data.items():
        setattr(node, key, value)
    apply_access_password(node, password)
    node.updated_at = utcnow()
    await node.save()
    return node


@router.post("/{node_id}/rotate-api-key", response_model=NodeWithApiKeyOut)
async def rotate_node_api_key(
    node_id: PydanticObjectId, _: User = Depends(require_staff)
) -> NodeWithApiKeyOut:
    node = await Node.get(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")
    api_key = await assign_new_api_key(node)
    node.updated_at = utcnow()
    await node.save()
    return node_with_api_key_out(node, api_key)


@router.delete("/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_node(
    node_id: PydanticObjectId, _: User = Depends(require_staff)
) -> None:
    node = await Node.get(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")
    await node.delete()