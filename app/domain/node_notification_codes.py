"""Códigos MQTT nilo-node → backend (notificaciones ligeras, extensible)."""

from __future__ import annotations

from enum import Enum
from typing import Any, TypedDict


class NodeNotificationCode(str, Enum):
    """Código estable; ampliar aquí y desplegar backend + documentar en nilo-node."""

    NAS_VIDEO_REGISTERED = "nas.video_registered"
    BACKEND_SAVE_ERROR = "storage.backend_save_error"
    NAS_SAVE_ERROR = "storage.nas_save_error"
    NODE_NOT_DEPLOYED = "system.node_not_deployed"
    NAS_STORAGE_LIMIT = "storage.nas_limit"


class CodeMeta(TypedDict):
    title_es: str
    severity: str  # info | warning | error


NODE_NOTIFICATION_CATALOG: dict[NodeNotificationCode, CodeMeta] = {
    NodeNotificationCode.NAS_VIDEO_REGISTERED: {
        "title_es": "Vídeo registrado en NAS",
        "severity": "info",
    },
    NodeNotificationCode.BACKEND_SAVE_ERROR: {
        "title_es": "Error al guardar en el backend",
        "severity": "error",
    },
    NodeNotificationCode.NAS_SAVE_ERROR: {
        "title_es": "Error al guardar en el NAS",
        "severity": "error",
    },
    NodeNotificationCode.NODE_NOT_DEPLOYED: {
        "title_es": "Sistema nilo-node no desplegado",
        "severity": "warning",
    },
    NodeNotificationCode.NAS_STORAGE_LIMIT: {
        "title_es": "Almacenamiento del NAS al límite",
        "severity": "warning",
    },
}


def catalog_entry_for_code(code: str) -> dict[str, Any] | None:
    try:
        key = NodeNotificationCode(code)
    except ValueError:
        return None
    meta = NODE_NOTIFICATION_CATALOG.get(key)
    if meta is None:
        return None
    return {"code": key.value, **meta}


def is_known_code(code: str) -> bool:
    return catalog_entry_for_code(code) is not None