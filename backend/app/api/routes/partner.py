"""Partner API keys and webhooks (USP #9), managed by the agency in its portal."""

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, get_principal
from app.config import get_settings
from app.db.models import ApiKey, WebhookDelivery, WebhookReceipt, WebhookSubscription
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import partner, webhooks

router = APIRouter(prefix="/api", tags=["partner"])


def require_agency_person(p: Principal = Depends(get_principal)) -> Principal:
    """Keys and webhooks are managed by a person at the agency, never by an API key."""
    if p.role != "requester" or p.agency_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "API keys and webhooks are managed by the agency in its portal")
    if p.api_key_id is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "An API key cannot manage keys or webhooks")
    return p


class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class WebhookIn(BaseModel):
    url: str = Field(min_length=1, max_length=500)  # https://..., or "test-receiver" in demo mode
    events: list[Literal["*", "ticket.created", "ticket.status_changed", "ticket.replied", "ticket.updated"]] = ["*"]


def _key_out(k: ApiKey) -> dict[str, Any]:
    return {"id": k.id, "name": k.name, "prefix": k.prefix, "created_at": k.created_at, "last_used_at": k.last_used_at,
            "revoked_at": k.revoked_at}


@router.get("/partner/keys")
def list_keys(_: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [_key_out(k) for k in db.scalars(select(ApiKey).order_by(ApiKey.revoked_at.is_not(None), ApiKey.created_at.desc()))]


@router.post("/partner/keys", status_code=status.HTTP_201_CREATED)
def create_key(body: KeyIn, p: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> dict[str, Any]:
    full, prefix, digest = partner.new_key()
    k = ApiKey(agency_id=p.agency_id, user_id=p.user_id, name=body.name.strip(), prefix=prefix, key_hash=digest, created_at=utcnow())
    db.add(k)
    db.commit()
    return {**_key_out(k), "key": full}  # the only time the full key is shown


@router.delete("/partner/keys/{key_id}")
def revoke_key(key_id: int, _: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> dict[str, Any]:
    k = db.get(ApiKey, key_id)  # RLS: only the agency's own keys
    if k is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Key not found")
    k.revoked_at = k.revoked_at or utcnow()
    db.commit()
    return _key_out(k)


def _hook_out(db: Session, s: WebhookSubscription) -> dict[str, Any]:
    recent = db.scalars(
        select(WebhookDelivery).where(WebhookDelivery.subscription_id == s.id).order_by(WebhookDelivery.id.desc()).limit(10)
    ).all()
    return {
        "id": s.id, "url": s.url, "test_receiver": s.url == webhooks.TEST_RECEIVER, "events": list(s.events), "active": s.active,
        "created_at": s.created_at, "created_by": s.created_by_label,
        "deliveries": [
            {"id": d.id, "event": d.event, "status": d.status, "attempts": d.attempts, "code": d.last_status_code,
             "error": d.last_error, "at": d.created_at, "delivered_at": d.delivered_at, "summary": d.payload.get("summary")}
            for d in recent
        ],
    }


@router.get("/partner/webhooks")
def list_webhooks(_: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> dict[str, Any]:
    subs = db.scalars(select(WebhookSubscription).where(WebhookSubscription.active.is_(True)).order_by(WebhookSubscription.id)).all()
    return {"events": list(webhooks.EVENTS), "test_receiver": get_settings().demo_mode, "webhooks": [_hook_out(db, s) for s in subs]}


@router.post("/partner/webhooks", status_code=status.HTTP_201_CREATED)
def create_webhook(body: WebhookIn, p: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> dict[str, Any]:
    url = body.url.strip()
    demo = get_settings().demo_mode
    if url == webhooks.TEST_RECEIVER:
        if not demo:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The test receiver is only available in demo mode")
    else:
        try:
            webhooks.check_url(url, demo=demo)
        except webhooks.WebhookUrlError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    secret = webhooks.new_secret()
    s = WebhookSubscription(agency_id=p.agency_id, url=url, secret=secret, events=list(dict.fromkeys(body.events)) or ["*"],
                            active=True, created_by_label=p.name, created_at=utcnow())
    db.add(s)
    db.commit()
    return {**_hook_out(db, s), "secret": secret}  # shown once: the receiver needs it to check signatures


@router.delete("/partner/webhooks/{hook_id}")
def delete_webhook(hook_id: int, _: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> dict[str, Any]:
    s = db.get(WebhookSubscription, hook_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Webhook not found")
    s.active = False
    db.commit()
    return {"id": s.id, "active": False}


@router.post("/partner/webhooks/{hook_id}/test")
def test_webhook(hook_id: int, _: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> dict[str, Any]:
    s = db.get(WebhookSubscription, hook_id)
    if s is None or not s.active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Webhook not found")
    d = webhooks.queue_test(db, s)
    db.commit()
    return {"delivery_id": d.id}


@router.get("/partner/receipts")
def receipts(_: Principal = Depends(require_agency_person), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Demo: what the test receiver got (newest first)."""
    rows = db.scalars(select(WebhookReceipt).order_by(WebhookReceipt.id.desc()).limit(20)).all()
    return [{"id": r.id, "event": r.event, "signature_ok": r.signature_ok, "received_at": r.received_at, "body": r.body} for r in rows]


@router.post("/demo/webhook-receiver/{hook_id}", include_in_schema=False)
async def demo_receiver(hook_id: int, request: Request) -> dict[str, Any]:
    """Demo stand-in for an agency's server: checks the signature like a real receiver should."""
    if not get_settings().demo_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    raw = await request.body()
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not JSON") from exc
    with session_for(SYSTEM) as db:
        s = db.get(WebhookSubscription, hook_id)
        if s is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook")
        ok = webhooks.verify(s.secret, raw, request.headers.get(webhooks.SIGNATURE_HEADER, ""))
        db.add(WebhookReceipt(agency_id=s.agency_id, subscription_id=s.id, event=str(body.get("event", "?"))[:40],
                              body=body, signature_ok=ok, received_at=utcnow()))
        db.commit()
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad signature")
    return {"received": True}
