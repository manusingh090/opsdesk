"""Live updates over WebSocket, fed by Postgres LISTEN/NOTIFY.

Publishing is transactional: after every ORM flush we queue a NOTIFY on the same
connection, and Postgres delivers it only if that transaction commits. So a
rolled-back write never announces itself, and every process running the API
(request handlers, the SLA monitor, a second worker) reaches every connected client.

Events carry only ids, never ticket content:  {"type": "ticket", "ticket_id": 1309, "agency_id": 2}
Personal events {"type": "alerts" | "reminders", "user_id": 7} reach only that user's connections.
Clients refetch over REST, where row-level security applies as usual. The hub also
filters before sending: an agency only receives events about its own tickets.

At scale the same events go through an outbox to Kafka (see README); the client
contract stays the same.

Presence ("who else is on this ticket, and are they typing") rides the same socket.
Staff browsers send small messages; the server stamps them with the signed-in user,
fans them out on a second channel so every API process hears them, and each process
keeps a short-lived list per ticket. Presence is advisory and never stored.
"""

import asyncio
import json
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from itertools import chain
from typing import Any

import psycopg
from fastapi import WebSocket
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.auth import Principal
from app.config import get_settings
from app.db.models import Automation, InboundEmail, Notification, Reminder, Ticket, User

log = logging.getLogger(__name__)
CHANNEL = "opsdesk_events"
PRESENCE_CHANNEL = "opsdesk_presence"
PERSONAL_EVENTS = ("alerts", "reminders")  # sent only to the user named in the event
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
        elif isinstance(obj, (Notification, Reminder)):
            continue  # personal rows: not news for everyone on the ticket (alerts announce to their owner)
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


VIEW_TTL = 45.0  # the browser repeats "viewing" every 20s
TYPE_TTL = 6.0  # the browser repeats "typing" at most every 3s while keys are pressed
BOXES = ("agency", "internal", "supplier")
STATES = ("viewing", "typing", "left")
RATE_WINDOW = 5.0
RATE_MAX = 10  # presence messages per connection per window; extra ones are dropped


@dataclass(eq=False)
class Client:
    ws: WebSocket
    principal: Principal
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=500))
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    ticket_id: int | None = None  # the ticket this connection last said it is viewing
    recent: deque = field(default_factory=deque)

    def send(self, ev: dict[str, Any]) -> None:
        try:
            self.queue.put_nowait(ev)
        except asyncio.QueueFull:  # slow client: drop the backlog, tell it to refetch
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait({"type": "resync"})

    def allowed(self, ev: dict[str, Any]) -> bool:
        if ev.get("type") in PERSONAL_EVENTS:  # someone's bell or reminders: only that person
            return ev.get("user_id") == self.principal.user_id
        if self.principal.is_staff:
            return True
        return ev.get("type") == "ticket" and ev.get("agency_id") == self.principal.agency_id


    def take_presence_slot(self, now: float) -> bool:
        """Simple rate limit: at most RATE_MAX presence messages in any RATE_WINDOW seconds."""
        while self.recent and now - self.recent[0] > RATE_WINDOW:
            self.recent.popleft()
        if len(self.recent) >= RATE_MAX:
            return False
        self.recent.append(now)
        return True


@dataclass
class Seen:
    user_id: int
    name: str
    seen_until: float
    box: str | None = None
    typing_until: float = 0.0


def presence_message(c: Client, msg: Any) -> list[dict[str, Any]]:
    """Validate one presence message from a browser and turn it into what gets broadcast.

    Who and which connection come from the session, never from the browser. A connection
    views one ticket at a time, so moving to another ticket also leaves the old one.
    """
    if not c.principal.is_staff or not isinstance(msg, dict):
        return []
    state, ticket_id, box = msg.get("state"), msg.get("ticket_id"), msg.get("box")
    if state not in STATES or type(ticket_id) is not int or not 0 < ticket_id < 2**31:
        return []
    if state == "typing" and box not in BOXES:
        return []
    base = {"conn": c.id, "user_id": c.principal.user_id, "name": c.principal.name[:80]}
    out: list[dict[str, Any]] = []
    if state == "left":
        if c.ticket_id != ticket_id:
            return []
        c.ticket_id = None
        return [{**base, "ticket_id": ticket_id, "state": "left"}]
    if c.ticket_id is not None and c.ticket_id != ticket_id:
        out.append({**base, "ticket_id": c.ticket_id, "state": "left"})
    c.ticket_id = ticket_id
    out.append({**base, "ticket_id": ticket_id, "state": state, "box": box if state == "typing" else None})
    return out


class Hub:
    def __init__(self) -> None:
        self.clients: set[Client] = set()
        # ticket id: connection id: what we last heard from it (from every process, via NOTIFY)
        self.presence: dict[int, dict[str, Seen]] = {}
        self.last_sent: dict[int, list[dict[str, Any]]] = {}

    def add(self, c: Client) -> None:
        self.clients.add(c)

    def remove(self, c: Client) -> None:
        self.clients.discard(c)
        if c.ticket_id is not None:  # drop it here at once; other processes hear the "left" NOTIFY
            self.presence_update({"conn": c.id, "ticket_id": c.ticket_id, "state": "left"})

    def publish(self, events: list[dict[str, Any]]) -> None:
        for c in list(self.clients):
            for ev in events:
                if c.allowed(ev):
                    c.send(ev)

    # ------------------------------------------------------------ presence

    def people(self, ticket_id: int, now: float) -> list[dict[str, Any]]:
        """One entry per person (several tabs collapse), typing wins over viewing."""
        by_user: dict[int, dict[str, Any]] = {}
        for s in self.presence.get(ticket_id, {}).values():
            typing = s.box if s.typing_until > now else None
            p = by_user.setdefault(s.user_id, {"user_id": s.user_id, "name": s.name, "typing": None})
            if typing and not p["typing"]:
                p["typing"] = typing
        return sorted(by_user.values(), key=lambda p: (p["name"], p["user_id"]))

    def presence_update(self, msg: dict[str, Any], now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        try:
            ticket_id, conn, state = int(msg["ticket_id"]), str(msg["conn"]), msg["state"]
            who = (int(msg["user_id"]), str(msg["name"])) if state in ("viewing", "typing") else None
        except (KeyError, TypeError, ValueError):
            return
        table = self.presence.setdefault(ticket_id, {})
        joined = None
        if state == "left":
            table.pop(conn, None)
        elif state in ("viewing", "typing"):
            seen = table.get(conn)
            if seen is None:
                assert who is not None
                seen = table[conn] = Seen(who[0], who[1], now + VIEW_TTL)
                joined = conn
            seen.seen_until = now + VIEW_TTL
            if state == "typing":
                seen.box, seen.typing_until = msg.get("box"), now + TYPE_TTL
        else:
            return
        if not table:
            self.presence.pop(ticket_id, None)
        self._announce(ticket_id, now, joined)

    def sweep(self, now: float | None = None) -> None:
        """Drop connections that stopped sending heartbeats, and typing that went quiet."""
        now = time.monotonic() if now is None else now
        for ticket_id in list(self.presence):
            table = self.presence[ticket_id]
            for conn in [k for k, s in table.items() if s.seen_until <= now]:
                del table[conn]
            if not table:
                del self.presence[ticket_id]
            self._announce(ticket_id, now)

    def _announce(self, ticket_id: int, now: float, joined: str | None = None) -> None:
        """Send the ticket's list to local staff on that ticket, only when it changed.

        A connection that just joined always gets the list, even if it looks the same
        (a second tab of someone already counted).
        """
        people = self.people(ticket_id, now)
        changed = people != self.last_sent.get(ticket_id, [])
        if people:
            self.last_sent[ticket_id] = people
        else:
            self.last_sent.pop(ticket_id, None)
        if not changed and joined is None:
            return
        ev = {"type": "presence", "ticket_id": ticket_id, "people": people}
        for c in list(self.clients):
            if c.principal.is_staff and c.ticket_id == ticket_id and (changed or c.id == joined):
                c.send(ev)

    async def sweep_forever(self, every: float = 2.0) -> None:
        while True:
            await asyncio.sleep(every)
            self.sweep()


hub = Hub()


def notify_presence(messages: list[dict[str, Any]]) -> None:
    """Blocking: NOTIFY presence to every API process (this one included). Run in a thread."""
    from app.db.session import app_engine

    with app_engine().begin() as conn:
        for m in messages:
            conn.execute(text("SELECT pg_notify(:c, :p)"), {"c": PRESENCE_CHANNEL, "p": json.dumps(m)})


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
                conn.execute(f"LISTEN {PRESENCE_CHANNEL}")
                log.info("live updates: listening on %s and %s", CHANNEL, PRESENCE_CHANNEL)
                while not stop.is_set():
                    for n in conn.notifies(timeout=1.0):
                        try:
                            data = json.loads(n.payload)
                        except ValueError:
                            continue
                        if n.channel == PRESENCE_CHANNEL:
                            if isinstance(data, dict):
                                loop.call_soon_threadsafe(hub.presence_update, data)
                        else:
                            loop.call_soon_threadsafe(hub.publish, data)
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
