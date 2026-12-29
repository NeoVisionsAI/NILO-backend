"""Restrict nilo-node API keys to their own ``node_id``."""

from beanie import PydanticObjectId
from fastapi import HTTPException, status

from app.api.principal import Principal


def enforce_node_scope(
    principal: Principal, node_id: PydanticObjectId | None
) -> PydanticObjectId | None:
    if principal.node is None:
        return node_id
    if node_id is not None and node_id != principal.node.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Node may only use its own node_id",
        )
    return principal.node.id


def assert_node_may_touch_session(
    principal: Principal, session_node_id: PydanticObjectId | None
) -> None:
    if principal.node is None:
        return
    if session_node_id is not None and session_node_id != principal.node.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Session does not belong to this node",
        )