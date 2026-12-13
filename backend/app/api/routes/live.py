import asyncio
import contextlib
import json
import logging
import time

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from app.auth import session_from_token
from app.platform.live import Client, hub, notify_presence, presence_message

log = logging.getLogger(__name__)
router = APIRouter(tags=["live"])
AUTH_TIMEOUT = 10
PING_TIMEOUT = 75  # the client pings every 25s


async def _broadcast(messages: list[dict]) -> None:
    if not messages:
        return
    try:
        await asyncio.to_thread(notify_presence, messages)
    except Exception:  # noqa: BLE001  presence is advisory; a lost message expires on its own
        log.warning("presence: could not notify", exc_info=True)


def _on_message(client: Client, raw: str) -> list[dict]:
    if raw == "ping" or not client.principal.is_staff:
        return []
    if len(raw) > 512 or not client.take_presence_slot(time.monotonic()):
        return []
    try:
        msg = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(msg, dict) or msg.get("type") != "presence":
        return []
    return presence_message(client, msg)


@router.websocket("/api/ws")
async def live(ws: WebSocket) -> None:
    """Live event stream. The token is sent as the first message, never in the URL."""
    await ws.accept()
    try:
        first = await asyncio.wait_for(ws.receive_json(), timeout=AUTH_TIMEOUT)
        principal, expires = session_from_token(str(first.get("token", "")))
    except (TimeoutError, HTTPException, ValueError, KeyError, AttributeError, WebSocketDisconnect):
        with contextlib.suppress(Exception):
            await ws.close(code=4401)
        return

    client = Client(ws, principal)
    hub.add(client)

    async def pump() -> None:
        while True:
            ev = await client.queue.get()
            await ws.send_json(ev)

    sender = asyncio.create_task(pump())
    try:
        await ws.send_json({"type": "hello", "role": principal.role})
        while True:
            left = expires - time.time()
            if left <= 0:
                await ws.close(code=4401)  # session expired
                break
            raw = await asyncio.wait_for(ws.receive_text(), timeout=min(PING_TIMEOUT, left))
            await _broadcast(_on_message(client, raw))
    except (WebSocketDisconnect, TimeoutError, RuntimeError):
        pass
    finally:
        last = client.ticket_id
        hub.remove(client)  # also drops this connection's presence here at once
        sender.cancel()
        if last is not None:
            p = client.principal
            await _broadcast([{"conn": client.id, "user_id": p.user_id, "name": p.name, "ticket_id": last, "state": "left"}])
