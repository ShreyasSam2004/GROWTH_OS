"""Request identity, permissions and tenant sessions."""
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.config import get_settings
from growthos.core.db import system_session, tenant_session
from growthos.core.errors import Forbidden
from growthos.core.security import verify_session
from growthos.models import Membership, User

COOKIE, ORG_COOKIE = "gos_session", "gos_org"
READ = {"read"}
PERMISSIONS: dict[str, set[str]] = {
    "viewer": READ,
    "sales": READ | {"leads", "conversations"},
    "marketer": READ | {"leads", "conversations", "campaigns", "agent"},
    "admin": READ | {"leads", "conversations", "campaigns", "agent", "approve", "settings", "export"},
    "owner": READ | {"leads", "conversations", "campaigns", "agent", "approve", "settings", "export", "owner"},
}


@dataclass(frozen=True)
class Account:
    user_id: uuid.UUID
    name: str
    email: str


@dataclass(frozen=True)
class Principal(Account):
    org_id: uuid.UUID
    role: str

    def can(self, permission: str) -> bool:
        return permission in PERMISSIONS[self.role]


def account(request: Request) -> Account:
    header = request.headers.get("authorization", "")
    token = header.removeprefix("Bearer ") if header.startswith("Bearer ") else ""
    if not token:
        token = request.cookies.get(COOKIE, "")
        # Cookies are sent automatically by browsers, so writes also need a header a foreign site cannot add.
        if token and request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-requested-with") != "growthos":
            raise Forbidden("This request did not come from GrowthOS")
    if not token:
        err = Forbidden("Sign in to continue")
        err.status = 401
        raise err
    claims = verify_session(token)
    sub = str(claims["sub"])
    with system_session() as db:
        user = db.scalar(select(User).where(User.id == uuid.UUID(sub) if claims.get("iss") == "growthos" else User.external_id == sub))
        if user is None or (user.sessions_from and claims["iat"] < int(user.sessions_from.timestamp())):
            err = Forbidden("Sign in to continue")
            err.status = 401
            raise err
        return Account(user.id, user.name, user.email)


def principal(request: Request, who: Annotated[Account, Depends(account)]) -> Principal:
    wanted = request.headers.get("x-org-id") or request.cookies.get(ORG_COOKIE)
    with system_session() as db:
        rows = list(db.scalars(select(Membership).where(Membership.user_id == who.user_id).order_by(Membership.created_at)))
    if not rows:
        raise Forbidden("Create a business first")
    member = next((m for m in rows if str(m.org_id) == wanted), None)
    if member is None:
        if request.headers.get("x-org-id"):
            raise Forbidden("You do not have access to that business")
        member = rows[0]
    return Principal(who.user_id, who.name, who.email, member.org_id, member.role)


def need(permission: str) -> Callable[..., Principal]:
    def check(p: Annotated[Principal, Depends(principal)]) -> Principal:
        if not p.can(permission):
            raise Forbidden("Your role does not allow this. Ask an owner or admin.")
        return p
    return check


def tenant_db(p: Annotated[Principal, Depends(principal)]) -> Iterator[Session]:
    with tenant_session(p.org_id) as db:
        yield db


# scope="function": the transaction commits before the response is sent, so clients never see unsaved success.
Db = Annotated[Session, Depends(tenant_db, scope="function")]
Me = Annotated[Principal, Depends(need("read"))]


def client_ip(request: Request) -> str:
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    n = get_settings().trusted_proxies
    if n and len(hops) >= n:
        return hops[-n]
    return request.client.host if request.client else "unknown"


def dump(row: Any, *fields: str, **extra: Any) -> dict[str, Any]:
    return {**{f: getattr(row, f) for f in fields}, **extra}
