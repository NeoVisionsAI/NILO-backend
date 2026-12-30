"""Topics MQTT hacia NILO-Node (comandos)."""

from __future__ import annotations

import re

NODE_SHORT_ID_RE = re.compile(r"^[0-9a-f]{8}$", re.IGNORECASE)


def node_short_id_from_device_uuid(device_uuid: str) -> str:
    """Primeros 8 hex del UUID del nodo (sin guiones), minúsculas — igual que nilo-node."""
    compact = device_uuid.replace("-", "").strip().lower()
    if len(compact) < 8:
        raise ValueError("device_uuid too short")
    return compact[:8]


def commands_topic_for_short_id(node_short_id: str, *, template: str) -> str:
    short = node_short_id.strip().lower()
    if not NODE_SHORT_ID_RE.match(short):
        raise ValueError("node_short_id must be 8 hex characters")
    return template.format(node_short_id=short)


def command_responses_topic_for_mac(mac_address: str) -> str:
    """Topic donde el nodo publica respuestas RPC (pareado con request_id)."""
    compact = (
        mac_address.replace(":", "").replace("-", "").lower().strip()
    )
    return f"nilo/nodes/{compact}/responses"