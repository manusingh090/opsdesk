import asyncio
import contextlib
import time

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from app.auth import session_from_token
from app.platform.live import Client, hub

router = APIRouter(tags=["live"])
AUTH_TIMEOUT = 10
PING_TIMEOUT = 75  # the client pings every 25s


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
            await asyncio.wait_for(ws.receive_text(), timeout=min(PING_TIMEOUT, left))
    except (WebSocketDisconnect, TimeoutError, RuntimeError):
        pass
    finally:
        hub.remove(client)
        sender.cancel()
