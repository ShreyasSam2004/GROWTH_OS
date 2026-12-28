"""Sign-up, sign-in, organisations and team."""
import secrets
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from growthos.config import get_settings
from growthos.core.db import system_session, tenant_session, utcnow
from growthos.core.errors import Conflict, DomainError, Forbidden, Invalid, NotFound, ProviderError
from growthos.core.http import request_json
from growthos.core.ratelimit import hit
from growthos.core.security import hash_password, issue_session, public_key, verify_password
from growthos.industries.base import all_industries
from growthos.models import BusinessProfile, Membership, Organization, User
from growthos.routers.deps import (
    COOKIE,
    ORG_COOKIE,
    PERMISSIONS,
    Account,
    Db,
    Principal,
    account,
    client_ip,
    need,
)
from growthos.services.common import audit, slugify

router = APIRouter(tags=["Account"])


WRONG = "That email and password did not work"


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class SignUp(Credentials):
    name: str = Field(min_length=1, max_length=100)


class NewOrg(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    industry: str
    mode: Literal["demo", "live"] = "demo"


def _cookie(res: Response, key: str, value: str) -> None:
    s = get_settings()
    res.set_cookie(key, value, max_age=s.session_hours * 3600, httponly=True, samesite="lax", secure=s.public_web_url.startswith("https"), path="/")


def _supabase(path: str, body: dict[str, Any], *, method: str = "POST", bearer: str = "", refused: str = WRONG) -> dict[str, Any]:
    s = get_settings()
    headers = {"apikey": s.supabase_publishable_key, **({"Authorization": f"Bearer {bearer}"} if bearer else {})}
    try:
        return request_json("Supabase Auth", method, f"{s.supabase_url}/auth/v1{path}", json=body, headers=headers, idempotent=False)
    except ProviderError as e:
        if e.details.get("http_status") in (400, 401, 422):
            raise Invalid(refused) from e
        raise


def _link_supabase_user(info: dict[str, Any]) -> uuid.UUID:
    """Mirror the verified Supabase identity. Matching is by Supabase id only, never by email alone.

    Browsers then get a GrowthOS session. Supabase's own access token lasts an hour, and renewing it would mean
    keeping a second, longer-lived secret in the browser."""
    with system_session() as db:
        meta = info.get("user_metadata") or {}
        db.execute(insert(User).values(email=info["email"].lower(), name=meta.get("name") or info["email"].split("@")[0], external_id=info["id"])
                   .on_conflict_do_update(index_elements=["external_id"], set_={"email": info["email"].lower()}))
        return db.execute(select(User.id).where(User.external_id == info["id"])).scalar_one()


@router.post("/auth/signup")
def signup(body: SignUp, request: Request, res: Response) -> dict[str, Any]:
    hit(f"signup:{client_ip(request)}", 10, 3600)
    email = body.email.lower()
    if get_settings().auth_mode == "supabase":
        out = _supabase("/signup", {"email": email, "password": body.password, "data": {"name": body.name}})
        if not out.get("access_token"):
            return {"needs_confirmation": True}
        _cookie(res, COOKIE, issue_session(str(_link_supabase_user(out["user"]))))
        return {"needs_confirmation": False}
    with system_session() as db:
        uid = db.execute(insert(User).values(email=email, name=body.name.strip(), password_hash=hash_password(body.password))
                         .on_conflict_do_nothing().returning(User.id)).scalar()
    if uid is None:
        raise Conflict("An account with this email already exists. Sign in instead.")
    _cookie(res, COOKIE, issue_session(str(uid)))
    return {"needs_confirmation": False}


@router.post("/auth/login")
def login(body: Credentials, request: Request, res: Response) -> dict[str, bool]:
    email = body.email.lower()
    hit(f"login:{client_ip(request)}", 30, 300)
    hit(f"login:{email}", 10, 300)
    if get_settings().auth_mode == "supabase":
        out = _supabase("/token?grant_type=password", {"email": email, "password": body.password})
        _cookie(res, COOKIE, issue_session(str(_link_supabase_user(out["user"]))))
        return {"ok": True}
    with system_session() as db:
        user = db.scalar(select(User).where(User.email == email))
        ok = verify_password(body.password, user.password_hash if user else None)
    if not ok or user is None:
        raise Invalid(WRONG)
    _cookie(res, COOKIE, issue_session(str(user.id)))
    return {"ok": True}


@router.post("/auth/logout")
def logout(res: Response) -> dict[str, bool]:
    res.delete_cookie(COOKIE, path="/")
    res.delete_cookie(ORG_COOKIE, path="/")
    return {"ok": True}


class NewPassword(BaseModel):
    current: str = Field(min_length=1, max_length=128)
    new: str = Field(min_length=8, max_length=128)


@router.post("/auth/password")
def change_password(body: NewPassword, res: Response, who: Annotated[Account, Depends(account)]) -> dict[str, bool]:
    """Needs the current password, and signs out every other device."""
    hit(f"password:{who.user_id}", 5, 300)
    wrong = "Your current password is not right"
    supabase = get_settings().auth_mode == "supabase"
    if supabase:
        token = _supabase("/token?grant_type=password", {"email": who.email, "password": body.current}, refused=wrong)["access_token"]
        _supabase("/user", {"password": body.new}, method="PUT", bearer=token, refused="Choose a different password. This one was refused.")
    with system_session() as db:
        user = db.get_one(User, who.user_id)
        if not supabase:
            if not verify_password(body.current, user.password_hash):
                raise Invalid(wrong)
            user.password_hash = hash_password(body.new)
        user.sessions_from = utcnow()
    _cookie(res, COOKIE, issue_session(str(who.user_id)))
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request, who: Annotated[Account, Depends(account)]) -> dict[str, Any]:
    with system_session() as db:
        rows = db.execute(select(Organization, Membership.role).join(Membership, Membership.org_id == Organization.id)
                          .where(Membership.user_id == who.user_id).order_by(Membership.created_at)).all()
    orgs = [{"id": o.id, "name": o.name, "slug": o.slug, "mode": o.mode, "industry": o.industry, "role": r, "onboarded": o.onboarded_at is not None} for o, r in rows]
    wanted = request.cookies.get(ORG_COOKIE)
    current = next((o for o in orgs if str(o["id"]) == wanted), orgs[0] if orgs else None)
    return {"user": {"id": who.user_id, "name": who.name, "email": who.email}, "orgs": orgs, "org": current,
            "permissions": sorted(PERMISSIONS[str(current["role"])]) if current else []}


@router.get("/industries")
def industries() -> list[dict[str, Any]]:
    return [{"key": i.key, "label": i.label, "segments": [{"key": s.key, "label": s.label, "kind": s.kind} for s in i.segments],
             "appointment": i.appointment_label, "capabilities": i.capabilities, "estimator": i.estimator.title if i.estimator else None} for i in all_industries().values()]


@router.post("/orgs")
def create_org(body: NewOrg, res: Response, who: Annotated[Account, Depends(account)]) -> dict[str, Any]:
    if body.industry not in all_industries():
        raise Invalid("Choose an industry from the list")
    with system_session() as db:
        if (db.scalar(select(func.count()).select_from(Membership).where(Membership.user_id == who.user_id, Membership.role == "owner")) or 0) >= 10:
            raise Conflict("You have reached the limit of ten businesses")
        slug = slugify(body.name)
        if db.scalar(select(Organization.id).where(Organization.slug == slug)):
            slug = f"{slug}-{secrets.token_hex(3)}"
        org = Organization(name=body.name.strip(), slug=slug, industry=body.industry, mode=body.mode, widget_key=public_key(), settings={})
        db.add(org)
        db.flush()
        db.add(Membership(org_id=org.id, user_id=who.user_id, role="owner"))
        db.add(BusinessProfile(org_id=org.id))
        org_id = org.id
    _cookie(res, ORG_COOKIE, str(org_id))
    return {"id": org_id, "slug": slug}


@router.post("/orgs/{org_id}/switch")
def switch(org_id: uuid.UUID, res: Response, who: Annotated[Account, Depends(account)]) -> dict[str, bool]:
    with system_session() as db:
        if not db.scalar(select(Membership.id).where(Membership.org_id == org_id, Membership.user_id == who.user_id)):
            raise NotFound("Business not found")
    _cookie(res, ORG_COOKIE, str(org_id))
    return {"ok": True}


# ---------------------------------------------------------------- team

Role = Literal["admin", "marketer", "sales", "viewer"]


class NewMember(BaseModel):
    email: EmailStr
    name: str = Field(default="", max_length=100)
    role: Role


@router.get("/team")
def team(db: Db) -> list[dict[str, Any]]:
    rows = db.execute(select(Membership.id, Membership.role, User.id, User.name, User.email).join(User, User.id == Membership.user_id).order_by(User.name)).all()
    return [{"id": m, "role": r, "user_id": u, "name": n, "email": e} for m, r, u, n, e in rows]


@router.post("/team")
def add_member(body: NewMember, p: Annotated[Principal, Depends(need("settings"))]) -> dict[str, Any]:
    email, password = body.email.lower(), None
    with system_session() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            if get_settings().auth_mode == "supabase":
                raise DomainError("Ask them to create an account first, then add them here")
            password = secrets.token_urlsafe(12)
            user = User(email=email, name=body.name or email.split("@")[0], password_hash=hash_password(password))
            db.add(user)
            db.flush()
        added = db.execute(insert(Membership).values(org_id=p.org_id, user_id=user.id, role=body.role).on_conflict_do_nothing().returning(Membership.id)).scalar()
        if added is None:
            raise Conflict("They are already on your team")
    with tenant_session(p.org_id) as tdb:
        audit(tdb, p.name, "team.added", None, email=email, role=body.role)
    return {"temporary_password": password}


@router.patch("/team/{member_id}")
def change_role(member_id: uuid.UUID, body: dict[str, Role], db: Db, p: Annotated[Principal, Depends(need("settings"))]) -> dict[str, bool]:
    m = db.get(Membership, member_id)
    if m is None:
        raise NotFound("Team member not found")
    if m.role == "owner":
        raise Forbidden("The owner's role cannot be changed")
    if "role" not in body:
        raise Invalid("Choose a role")
    m.role = body["role"]
    audit(db, p.name, "team.role", m, role=m.role)
    return {"ok": True}


@router.delete("/team/{member_id}")
def remove_member(member_id: uuid.UUID, db: Db, p: Annotated[Principal, Depends(need("settings"))]) -> dict[str, bool]:
    m = db.get(Membership, member_id)
    if m is None:
        raise NotFound("Team member not found")
    if m.role == "owner":
        raise Forbidden("The owner cannot be removed")
    db.delete(m)
    audit(db, p.name, "team.removed", None, member=str(member_id))
    return {"ok": True}
