"""Per-node API keys for nilo-node ingestion (Bearer nilo_nk_…)."""

import hashlib
import secrets

from fastapi import HTTPException, status

from app.models.node import Node

API_KEY_PREFIX = "nilo_nk_"


def is_node_api_key_token(token: str) -> bool:
    return token.startswith(API_KEY_PREFIX) and len(token) > len(API_KEY_PREFIX) + 16


def hash_node_api_key(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def generate_node_api_key() -> str:
    return f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"


async def authenticate_node_api_key(plain: str) -> Node:
    digest = hash_node_api_key(plain)
    node = await Node.find_one(Node.api_key_hash == digest)
    if node is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid node API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return node


async def assign_new_api_key(node: Node) -> str:
    """Generate, store hash on ``node``, return plaintext once."""
    plain = generate_node_api_key()
    node.api_key_hash = hash_node_api_key(plain)
    return plain