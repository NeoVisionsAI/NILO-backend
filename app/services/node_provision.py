"""Create nodes with API keys."""

from app.models.node import Node
from app.services.node_api_key import assign_new_api_key
from app.services.node_auth import apply_access_password


async def insert_node_with_api_key(
    node: Node, access_password: str | None
) -> str:
    apply_access_password(node, access_password)
    api_key = await assign_new_api_key(node)
    await node.insert()
    return api_key