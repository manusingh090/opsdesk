from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.routes.tickets import _detail, _load
from app.api.schemas import RecipientsIn, ThreadCreate, ThreadMessageIn, ThreadPatch, TicketDetail
from app.auth import Principal, get_db, require_staff
from app.db.models import Contact, User
from app.tickets import idempotency
from app.tickets import side_threads as svc

router = APIRouter(prefix="/api/tickets/{ticket_id}/threads", tags=["side conversations"])
contacts_router = APIRouter(prefix="/api", tags=["side conversations"])


def _actor(db: Session, p: Principal) -> User:
    user = db.get(User, p.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    return user


def _recipients(items) -> list[svc.Recipient]:  # noqa: ANN001
    return [svc.Recipient(r.name, r.email, r.kind) for r in items]


def _thread(db: Session, ticket, thread_id: int):  # noqa: ANN001, ANN202
    try:
        return svc.get_thread(db, ticket, thread_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def start_thread(
    ticket_id: int,
    body: ThreadCreate,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=100),
    p: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
) -> TicketDetail:
    t = _load(db, ticket_id)
    if idempotency.claim(db, p, idempotency_key, f"thread:{t.id}", body.model_dump(mode="json")) is not None:
        response.status_code = status.HTTP_200_OK
        response.headers[idempotency.REPLAY_HEADER] = "true"
        return _detail(db, p, t.id)
    try:
        thread = svc.start_thread(
            db, t, subject=body.subject, recipients=_recipients(body.recipients), body=body.body.strip(), actor=_actor(db, p)
        )
        idempotency.bind(db, thread.id)
    except svc.ThreadError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    db.commit()
    return _detail(db, p, t.id)


@router.post("/{thread_id}/messages", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def post_message(
    ticket_id: int,
    thread_id: int,
    body: ThreadMessageIn,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=100),
    p: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
) -> TicketDetail:
    t = _load(db, ticket_id)
    thread = _thread(db, t, thread_id)
    if idempotency.claim(db, p, idempotency_key, f"thread-message:{thread.id}", body.model_dump(mode="json")) is not None:
        response.status_code = status.HTTP_200_OK
        response.headers[idempotency.REPLAY_HEADER] = "true"
        return _detail(db, p, t.id)
    actor = _actor(db, p)
    try:
        if body.direction == "inbound":
            if body.from_participant_id is None:
                raise svc.ThreadError("Choose which recipient replied")
            msg = svc.log_reply(db, t, thread, participant_id=body.from_participant_id, body=body.body.strip(), actor=actor)
        else:
            msg = svc.send_message(db, t, thread, body=body.body.strip(), actor=actor)
        db.flush()
        idempotency.bind(db, msg.id)
    except svc.ThreadError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return _detail(db, p, t.id)


@router.put("/{thread_id}/recipients", response_model=TicketDetail)
def set_recipients(
    ticket_id: int, thread_id: int, body: RecipientsIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> TicketDetail:
    t = _load(db, ticket_id)
    thread = _thread(db, t, thread_id)
    try:
        svc.set_recipients(db, t, thread, _recipients(body.recipients), actor=_actor(db, p))
    except svc.ThreadError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    db.commit()
    return _detail(db, p, t.id)


@router.patch("/{thread_id}", response_model=TicketDetail)
def patch_thread(
    ticket_id: int, thread_id: int, body: ThreadPatch, p: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> TicketDetail:
    t = _load(db, ticket_id)
    thread = _thread(db, t, thread_id)
    svc.set_status(db, t, thread, body.status, actor=_actor(db, p))
    db.commit()
    return _detail(db, p, t.id)


@contacts_router.get("/contacts")
def contacts(
    ticket_id: int | None = None,
    q: str | None = Query(None, max_length=100),
    _: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Recipient suggestions: the ticket's supplier, hotel, regional TBO desk and agency first."""
    out: list[dict] = []
    seen: set[str] = set()

    def add(name: str, email: str, kind: str, why: str) -> None:
        if email not in seen:
            seen.add(email)
            out.append({"name": name, "email": email, "kind": kind, "why": why})

    if ticket_id is not None:
        t = _load(db, ticket_id)
        conds = [Contact.region == t.region]
        if t.supplier_name:
            conds.append(Contact.supplier_name == t.supplier_name)
        if t.hotel_name:
            conds.append(Contact.hotel_name == t.hotel_name)
        rank = {"Booking supplier": 0, "Booking hotel": 1, "Regional TBO desk": 2}
        found = []
        for c in db.scalars(select(Contact).where(or_(*conds)).order_by(Contact.name)):
            why = (
                "Booking supplier" if c.supplier_name and c.supplier_name == t.supplier_name
                else "Booking hotel" if c.hotel_name and c.hotel_name == t.hotel_name
                else "Regional TBO desk"
            )
            found.append((rank[why], c, why))
        for _, c, why in sorted(found, key=lambda f: (f[0], f[1].name)):
            add(c.name, c.email, c.kind, why)
        for u in db.scalars(select(User).where(User.agency_id == t.agency_id, User.role == "requester")):
            add(u.name, u.email, "agency", "Agency contact")
    if q:
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        for c in db.scalars(
            select(Contact).where(or_(Contact.name.ilike(like), Contact.email.ilike(like))).order_by(Contact.name).limit(20)
        ):
            add(c.name, c.email, c.kind, "Directory")
    return out
