"""Demo authentication (signed JWT) and role checks.

Demo login is an accepted hackathon assumption; production would swap in the TBO IdP.
"""

import base64
import hashlib
import hmac
import secrets
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import User
from app.db.session import RlsContext, session_for, utcnow
from app.platform import partner

_ITERATIONS = 210_000
STAFF_ROLES = ("agent", "em", "lead")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), _unb64(salt), int(iterations))
    return hmac.compare_digest(dk, _unb64(digest))


# Used to spend the same time on unknown emails as on wrong passwords.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


@dataclass(frozen=True)
class Principal:
    user_id: int
    role: str
    agency_id: int | None
    name: str
    api_key_id: int | None = None  # set when the caller is a partner system using an API key

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF_ROLES

    @property
    def rls(self) -> RlsContext:
        return RlsContext(self.role, self.agency_id, self.user_id)


def issue_token(user: User) -> str:
    s = get_settings()
    now = utcnow()
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "agency_id": user.agency_id,
        "name": user.name,
        "iat": now,
        "exp": now + timedelta(minutes=s.jwt_ttl_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


_bearer = HTTPBearer(auto_error=False)


def session_from_token(token: str) -> tuple[Principal, int]:
    """Validate a session token. Returns the principal and its expiry (unix seconds)."""
    try:
        data = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
        if data.get("scope"):  # scoped tokens (e.g. export links) are not sessions
            raise ValueError("scoped token")
        return Principal(int(data["sub"]), data["role"], data.get("agency_id"), data["name"]), int(data["exp"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired session") from exc


def get_principal(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    if partner.is_api_key(creds.credentials):
        return partner.principal_for(creds.credentials)
    return session_from_token(creds.credentials)[0]


EXPORT_LINK_SECONDS = 120


def issue_export_token(p: Principal, filters: dict) -> str:
    """Short-lived, single-purpose token so a browser can stream a download without a header."""
    now = utcnow()
    payload = {
        "sub": str(p.user_id),
        "role": p.role,
        "agency_id": p.agency_id,
        "name": p.name,
        "scope": "export",
        "filters": filters,
        "jti": secrets.token_hex(8),
        "iat": now,
        "exp": now + timedelta(seconds=EXPORT_LINK_SECONDS),
    }
    return jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")


def decode_export_token(token: str) -> tuple[Principal, dict]:
    try:
        data = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
        if data.get("scope") != "export":
            raise ValueError("not an export token")
        return Principal(int(data["sub"]), data["role"], data.get("agency_id"), data["name"]), dict(data["filters"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Export link is invalid or has expired") from exc


def require_roles(*roles: str) -> Callable[[Principal], Principal]:
    def dep(p: Principal = Depends(get_principal)) -> Principal:
        if p.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role cannot do this")
        return p

    return dep


require_staff = require_roles(*STAFF_ROLES)


def get_db(p: Principal = Depends(get_principal)) -> Iterator[Session]:
    """Session scoped to the caller by Postgres row-level security."""
    with session_for(p.rls) as session:
        yield session
