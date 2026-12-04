"""MQTT client for commands (subscribe) and status (publish)."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import Any

from app.core.config import settings

logger = logging.getLogger("nilo.mqtt")

_client = None
_loop_thread: threading.Thread | None = None
_connected = False
_lock = threading.Lock()


def is_mqtt_connected() -> bool:
    with _lock:
        return _connected


def _on_connect(client, userdata, flags, reason_code, properties=None):  # noqa: ANN001
    global _connected
    if reason_code == 0:
        with _lock:
            _connected = True
        topics = settings.mqtt_subscribe_topics_list()
        for topic in topics:
            client.subscribe(topic)
            logger.info("MQTT subscribed %s", topic)
        client.publish(
            settings.MQTT_STATUS_TOPIC,
            json.dumps({"status": "online", "service": settings.PROJECT_NAME}),
            qos=1,
            retain=True,
        )
    else:
        logger.error("MQTT connect failed reason_code=%s", reason_code)


def _on_disconnect(client, userdata, reason_code, properties=None):  # noqa: ANN001
    global _connected
    with _lock:
        _connected = False
    logger.warning("MQTT disconnected reason_code=%s", reason_code)


def _on_message(client, userdata, msg):  # noqa: ANN001
    payload = msg.payload.decode(errors="replace")
    logger.info("MQTT message topic=%s payload=%s", msg.topic, payload[:500])


def _run_client() -> None:
    global _client
    import paho.mqtt.client as mqtt

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=settings.MQTT_CLIENT_ID,
    )
    client.username_pw_set(settings.MQTT_USER, settings.MQTT_PASSWORD)
    client.on_connect = _on_connect
    client.on_disconnect = _on_disconnect
    client.on_message = _on_message
    _client = client
    try:
        client.connect(
            settings.MQTT_HOST,
            settings.MQTT_PORT,
            keepalive=settings.MQTT_KEEPALIVE,
        )
        client.loop_forever()
    except Exception:  # noqa: BLE001
        logger.exception("MQTT loop exited")


async def start_mqtt_bus() -> None:
    if not settings.MQTT_ENABLED:
        return
    global _loop_thread
    if _loop_thread is not None and _loop_thread.is_alive():
        return
    logger.info(
        "Starting MQTT bus %s:%s as %s",
        settings.MQTT_HOST,
        settings.MQTT_PORT,
        settings.MQTT_USER,
    )
    _loop_thread = threading.Thread(target=_run_client, name="mqtt-bus", daemon=True)
    _loop_thread.start()
    await asyncio.sleep(0.5)


async def stop_mqtt_bus() -> None:
    global _client, _loop_thread, _connected
    if _client is not None:
        try:
            _client.publish(
                settings.MQTT_STATUS_TOPIC,
                json.dumps({"status": "offline"}),
                qos=1,
                retain=True,
            )
            _client.disconnect()
        except Exception:  # noqa: BLE001
            pass
    with _lock:
        _connected = False
    _client = None
    _loop_thread = None


def publish_json(topic: str, payload: dict[str, Any], *, qos: int = 1) -> None:
    if _client is None:
        raise RuntimeError("MQTT client not running")
    _client.publish(topic, json.dumps(payload), qos=qos)