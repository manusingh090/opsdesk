from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.schemas import DemoAccount, LoginIn, TokenOut, UserOut
from app.auth import _DUMMY_HASH, Principal, get_db, get_principal, issue_token, verify_password
from app.config import get_settings
from app.db.models import User
from app.db.session import SYSTEM, session_for
from app.platform import login_guard

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_out(u: User) -> UserOut:
    return UserOut(
        id=u.id, name=u.name, email=u.email, role=u.role, agency_id=u.agency_id,
        agency_name=u.agency.name if u.agency else None,
    )


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request) -> TokenOut:
    email = body.email.strip().lower()
    address = login_guard.client_address(request)
    if wait := login_guard.retry_after(address, email):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many wrong passwords. Try again in {max(1, round(wait / 60))} min.",
            headers={"Retry-After": str(wait)},
        )
    # Who is logging in is unknown until the password checks out, so look up in system context.
    with session_for(SYSTEM) as db:
        user = db.scalar(select(User).options(selectinload(User.agency)).where(func.lower(User.email) == email))
        ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
        if user is None or not ok:
            login_guard.failed(address, email)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
        login_guard.succeeded(address, email)
        return TokenOut(access_token=issue_token(user), user=_user_out(user))


@router.get("/me", response_model=UserOut)
def me(p: Principal = Depends(get_principal), db=Depends(get_db)) -> UserOut:
    user = db.scalar(select(User).options(selectinload(User.agency)).where(User.id == p.user_id))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    return _user_out(user)


@router.get("/demo-accounts", response_model=list[DemoAccount])
def demo_accounts() -> list[DemoAccount]:
    if not get_settings().demo_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    order = {"requester": 0, "agent": 1, "em": 2, "lead": 3}
    with session_for(SYSTEM) as db:
        users = db.scalars(select(User).options(selectinload(User.agency))).all()
        users = sorted(users, key=lambda u: (order[u.role], u.id))
        return [
            DemoAccount(email=u.email, name=u.name, role=u.role, agency_name=u.agency.name if u.agency else None)
            for u in users
        ]
