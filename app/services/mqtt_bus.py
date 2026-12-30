"""MQTT client for commands (subscribe) and status (publish)."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.core.config import settings

logger = logging.getLogger("nilo.mqtt")

_client = None
_loop_thread: threading.Thread | None = None
_connected = False
_lock = threading.Lock()
_async_loop: asyncio.AbstractEventLoop | None = None
_inbox_lock = threading.Lock()


@dataclass(frozen=True)
class MqttInboxItem:
    id: str
    topic: str
    payload: str
    received_at: datetime


_inbox: deque[MqttInboxItem] = deque(maxlen=200)
_response_lock = threading.Lock()
_pending_responses: dict[str, asyncio.Future] = {}


def _inbox_maxlen() -> int:
    return max(50, settings.MQTT_INBOX_MAX)


def _capture_inbox(topic: str, payload: str) -> None:
    prefix = settings.MQTT_INBOX_TOPIC_PREFIX
    if not topic.startswith(prefix):
        return
    item = MqttInboxItem(
        id=uuid.uuid4().hex,
        topic=topic,
        payload=payload,
        received_at=datetime.now(timezone.utc),
    )
    global _inbox
    with _inbox_lock:
        max_len = _inbox_maxlen()
        if _inbox.maxlen != max_len:
            _inbox = deque(_inbox, maxlen=max_len)
        _inbox.append(item)


def list_inbox(*, since: datetime | None = None, limit: int = 50) -> list[MqttInboxItem]:
    with _inbox_lock:
        items = list(_inbox)
    if since is not None:
        items = [i for i in items if i.received_at > since]
    return items[-limit:]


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


def _is_node_notification_topic(topic: str) -> bool:
    t = topic.strip()
    if t == "nilo/nodes/events":
        return True
    return t.startswith("nilo/nodes/") and t.endswith("/events")


def _is_command_response_topic(topic: str) -> bool:
    t = topic.strip()
    return t.startswith("nilo/nodes/") and t.endswith("/responses")


def _try_complete_response(topic: str, payload: str) -> None:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return
    if not isinstance(data, dict):
        return
    request_id = data.get("request_id")
    if not request_id or not isinstance(request_id, str):
        return
    with _response_lock:
        fut = _pending_responses.get(request_id)
    if fut is None or fut.done() or _async_loop is None:
        return

    def _set() -> None:
        if not fut.done():
            fut.set_result({"topic": topic, **data})

    _async_loop.call_soon_threadsafe(_set)


async def wait_for_response(request_id: str, *, timeout_sec: float) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()
    with _response_lock:
        _pending_responses[request_id] = fut
    try:
        return await asyncio.wait_for(fut, timeout=timeout_sec)
    except asyncio.TimeoutError:
        raise TimeoutError(f"MQTT response timeout for request_id={request_id}") from None
    finally:
        with _response_lock:
            _pending_responses.pop(request_id, None)


def _on_message(client, userdata, msg):  # noqa: ANN001
    payload = msg.payload.decode(errors="replace")
    topic = msg.topic
    logger.info("MQTT message topic=%s payload=%s", topic, payload[:500])
    _capture_inbox(topic, payload)
    if _is_command_response_topic(topic):
        _try_complete_response(topic, payload)
    if _is_node_notification_topic(topic) and _async_loop is not None:
        from app.services.node_notification_mqtt import ingest_node_notification

        asyncio.run_coroutine_threadsafe(
            ingest_node_notification(topic, payload),
            _async_loop,
        )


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
    global _loop_thread, _async_loop
    _async_loop = asyncio.get_running_loop()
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