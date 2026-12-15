"""Outbound webhooks (USP #9): tell an agency's systems when its tickets change.

Every public timeline event (what the agency can already see in the portal) becomes a
webhook event for that agency's subscriptions:

    ticket.created         a ticket was raised (portal, email, API or proactively by TBO)
    ticket.status_changed  e.g. open -> pending, resolved
    ticket.replied         a new reply on the conversation
    ticket.updated         anything else public: SLA, refund, disruption, linking...

Deliveries are queued in the same transaction as the change (so a rolled-back change
sends nothing), then posted by a worker with retries (30s, 2m, 10m, 1h; failed after 5).
Each request is signed so the receiver can check it came from OpsDesk:

    X-OpsDesk-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<body>")>

The payload carries only what the agency can see; for more, the partner calls the API.
URLs must be https; in demo mode a built-in test receiver records what arrives.
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Ticket, WebhookDelivery, WebhookSubscription
from app.db.session import SYSTEM, session_for, utcnow

EVENTS = ("ticket.created", "ticket.status_changed", "ticket.replied", "ticket.updated")
KIND_EVENT = {"created": "ticket.created", "status": "ticket.status_changed", "reply": "ticket.replied"}
BACKOFF = (timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10), timedelta(hours=1))
MAX_ATTEMPTS = 5
TIMEOUT = 8.0
SIGNATURE_HEADER = "X-OpsDesk-Signature"
TEST_RECEIVER = "test-receiver"
log = logging.getLogger(__name__)


class WebhookUrlError(ValueError):
    pass


def new_secret() -> str:
    return f"whsec_{secrets.token_urlsafe(24)}"


def sign(secret: str, body: bytes, ts: int) -> str:
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify(secret: str, body: bytes, header: str, now: int | None = None, tolerance: int = 300) -> bool:
    """What a receiver does (and what the test receiver does)."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        ts = int(parts["t"])
    except (ValueError, KeyError):
        return False
    if abs((now or int(time.time())) - ts) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, body, ts), header)


def check_url(url: str, *, demo: bool) -> None:
    """https only, and never an internal address (no reaching into TBO's network)."""
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname:
        raise WebhookUrlError("The URL must start with https://")
    if demo:
        return
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise WebhookUrlError("The host does not resolve") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise WebhookUrlError("The URL points to a private or internal address")


def event_for(kind: str) -> str:
    return KIND_EVENT.get(kind, "ticket.updated")


def payload(event: str, t: Ticket, summary: str, actor: str, at: datetime) -> dict[str, Any]:
    return {
        "event": event,
        "occurred_at": at.isoformat(),
        "ticket": {
            "id": t.id, "title": t.title, "status": t.status, "priority": t.priority, "tboh": t.tboh,
            "sla_due_at": t.sla_due_at.isoformat() if t.sla_due_at else None,
        },
        "summary": summary,
        "actor": actor,
    }


def _subscriptions(db: Session, agency_id: int) -> list[WebhookSubscription]:
    cache: dict[int, list[WebhookSubscription]] = db.info.setdefault("webhook_subs", {})
    if agency_id not in cache:
        cache[agency_id] = list(db.scalars(
            select(WebhookSubscription).where(WebhookSubscription.agency_id == agency_id, WebhookSubscription.active.is_(True))
        ))
    return cache[agency_id]


def enqueue(db: Session, t: Ticket, kind: str, summary: str, actor: str, at: datetime) -> int:
    """Queue one delivery per matching subscription (called for every public timeline event)."""
    subs = _subscriptions(db, t.agency_id)
    if not subs:
        return 0
    event = event_for(kind)
    body = payload(event, t, summary, actor, at)
    n = 0
    for s in subs:
        if "*" in s.events or event in s.events:
            db.add(WebhookDelivery(agency_id=t.agency_id, subscription_id=s.id, event=event, payload=body,
                                   status="queued", attempts=0, next_attempt_at=utcnow(), created_at=utcnow()))
            n += 1
    return n


def queue_test(db: Session, s: WebhookSubscription) -> WebhookDelivery:
    d = WebhookDelivery(
        agency_id=s.agency_id, subscription_id=s.id, event="ping",
        payload={"event": "ping", "occurred_at": utcnow().isoformat(), "summary": "Test event from OpsDesk"},
        status="queued", attempts=0, next_attempt_at=utcnow(), created_at=utcnow(),
    )
    db.add(d)
    return d


def target_url(s: WebhookSubscription) -> str:
    if s.url == TEST_RECEIVER:  # demo: the API's own test receiver, reached inside the container
        return f"http://127.0.0.1:8000/api/demo/webhook-receiver/{s.id}"
    return s.url


def _claim(now: datetime, limit: int = 50) -> list[int]:
    with session_for(SYSTEM) as db:
        rows = db.scalars(
            select(WebhookDelivery).where(WebhookDelivery.status == "queued", WebhookDelivery.next_attempt_at <= now)
            .order_by(WebhookDelivery.id).limit(limit).with_for_update(skip_locked=True)
        ).all()
        for d in rows:  # lease: another worker skips them until this one reports back
            d.next_attempt_at = now + timedelta(minutes=2)
        db.commit()
        return [d.id for d in rows]


def _post(url: str, secret: str, d_id: int, event: str, body: bytes) -> tuple[int | None, str]:
    headers = {
        "Content-Type": "application/json", "User-Agent": "OpsDesk-Webhooks/1",
        "X-OpsDesk-Event": event, "X-OpsDesk-Delivery": str(d_id),
        SIGNATURE_HEADER: sign(secret, body, int(time.time())),
    }
    try:
        r = httpx.post(url, content=body, headers=headers, timeout=TIMEOUT, follow_redirects=False)
        return r.status_code, "" if r.status_code < 300 else f"HTTP {r.status_code}"
    except httpx.HTTPError as exc:
        return None, type(exc).__name__


def deliver_due(now: datetime | None = None) -> int:
    """Post queued deliveries. Returns how many were delivered."""
    now = now or utcnow()
    ok = 0
    for d_id in _claim(now):
        with session_for(SYSTEM) as db:
            d = db.get(WebhookDelivery, d_id)
            s = db.get(WebhookSubscription, d.subscription_id) if d else None
            if d is None or s is None:
                continue
            url, secret, event = target_url(s), s.secret, d.event
            body = json.dumps({"id": d.id, **d.payload}, separators=(",", ":")).encode()
            internal = s.url == TEST_RECEIVER
            db.rollback()  # no transaction open during the request
        try:  # again at send time: the name may point somewhere internal by now (DNS rebinding)
            if not internal:
                check_url(url, demo=get_settings().demo_mode)
            code, error = _post(url, secret, d_id, event, body)
        except WebhookUrlError as exc:
            code, error = None, str(exc)
        with session_for(SYSTEM) as db:
            d = db.get_one(WebhookDelivery, d_id)
            d.attempts += 1
            d.last_status_code, d.last_error = code, error or None
            if code is not None and 200 <= code < 300:
                d.status, d.delivered_at = "sent", utcnow()
                ok += 1
            elif d.attempts >= MAX_ATTEMPTS:
                d.status = "failed"
            else:
                d.status, d.next_attempt_at = "queued", utcnow() + BACKOFF[min(d.attempts - 1, len(BACKOFF) - 1)]
            db.commit()
    return ok


def demo_allowed() -> bool:
    return get_settings().demo_mode
