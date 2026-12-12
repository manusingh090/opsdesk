"""Live updates over WebSocket, fed by Postgres LISTEN/NOTIFY.

Publishing is transactional: after every ORM flush we queue a NOTIFY on the same
connection, and Postgres delivers it only if that transaction commits. So a
rolled-back write never announces itself, and every process running the API
(request handlers, the SLA monitor, a second worker) reaches every connected client.

Events carry only ids, never ticket content:  {"type": "ticket", "ticket_id": 1309, "agency_id": 2}
Clients refetch over REST, where row-level security applies as usual. The hub also
filters before sending: an agency only receives events about its own tickets.

At scale the same events go through an outbox to Kafka (see README); the client
contract stays the same.
"""

import asyncio
import json
import logging
import threading
from dataclasses import dataclass, field
from itertools import chain
from typing import Any

import psycopg
from fastapi import WebSocket
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.auth import Principal
from app.config import get_settings
from app.db.models import Automation, InboundEmail, Ticket, User

log = logging.getLogger(__name__)
CHANNEL = "opsdesk_events"
MAX_EVENTS_PER_NOTIFY = 60  # keeps each payload well under Postgres' 8000-byte limit


def collect_events(objects) -> list[dict[str, Any]]:  # noqa: ANN001
    seen: set[tuple] = set()
    for obj in objects:
        if isinstance(obj, Ticket):
            if obj.id is not None:
                seen.add(("ticket", obj.id, obj.agency_id))
        elif isinstance(obj, InboundEmail):
            seen.add(("inbox", None, None))
            if obj.ticket_id is not None:
                seen.add(("ticket", obj.ticket_id, obj.agency_id))
        elif isinstance(obj, Automation):
            seen.add(("automations", None, None))
        elif isinstance(obj, User):
            if obj.role in ("agent", "em"):
                seen.add(("agents", None, None))
        else:
            ticket_id = getattr(obj, "ticket_id", None)
            if ticket_id is not None:
                seen.add(("ticket", ticket_id, getattr(obj, "agency_id", None)))
    return [{"type": k, "ticket_id": t, "agency_id": a} for k, t, a in sorted(seen, key=str)]


def chunks(events: list[dict[str, Any]], size: int = MAX_EVENTS_PER_NOTIFY) -> list[str]:
    return [json.dumps(events[i : i + size], separators=(",", ":")) for i in range(0, len(events), size)]


@event.listens_for(Session, "after_flush")
def _notify_after_flush(session: Session, flush_context) -> None:  # noqa: ANN001
    events = collect_events(chain(session.new, session.dirty, session.deleted))
    if not events:
        return
    conn = session.connection()
    for payload in chunks(events):
        conn.execute(text("SELECT pg_notify(:c, :p)"), {"c": CHANNEL, "p": payload})


# ---------------------------------------------------------------- hub


@dataclass(eq=False)
class Client:
    ws: WebSocket
    principal: Principal
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=500))

    def allowed(self, ev: dict[str, Any]) -> bool:
        if self.principal.is_staff:
            return True
        return ev.get("type") == "ticket" and ev.get("agency_id") == self.principal.agency_id


class Hub:
    def __init__(self) -> None:
        self.clients: set[Client] = set()

    def add(self, c: Client) -> None:
        self.clients.add(c)

    def remove(self, c: Client) -> None:
        self.clients.discard(c)

    def publish(self, events: list[dict[str, Any]]) -> None:
        for c in list(self.clients):
            for ev in events:
                if c.allowed(ev):
                    try:
                        c.queue.put_nowait(ev)
                    except asyncio.QueueFull:  # slow client: drop the backlog, tell it to refetch
                        while not c.queue.empty():
                            c.queue.get_nowait()
                        c.queue.put_nowait({"type": "resync"})
                        break


hub = Hub()


def _conninfo() -> str:
    s = get_settings()
    return psycopg.conninfo.make_conninfo(
        host=s.db_host, port=s.db_port, dbname=s.db_name, user=s.db_app_user, password=s.db_app_password
    )


def _listen(loop: asyncio.AbstractEventLoop, stop: threading.Event) -> None:
    """Blocking LISTEN loop in a thread (works on every OS event loop), reconnecting on failure."""
    while not stop.is_set():
        try:
            with psycopg.connect(_conninfo(), autocommit=True) as conn:
                conn.execute(f"LISTEN {CHANNEL}")
                log.info("live updates: listening on %s", CHANNEL)
                while not stop.is_set():
                    for n in conn.notifies(timeout=1.0):
                        try:
                            events = json.loads(n.payload)
                        except ValueError:
                            continue
                        loop.call_soon_threadsafe(hub.publish, events)
        except Exception:  # noqa: BLE001
            if not stop.is_set():
                log.warning("live updates: listener lost its connection; retrying", exc_info=True)
                stop.wait(2)


class Listener:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._thread = threading.Thread(target=_listen, args=(loop, self._stop), name="live-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
