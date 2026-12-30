"""Facebook and Instagram: connection, content calendar, standing permission, brand and results."""
import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Cookie, Depends, Form, Request, Response, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from growthos.adapters.registry import org_mode
from growthos.agent.llm import get_llm
from growthos.config import get_settings
from growthos.core.db import now, tenant_session
from growthos.core.errors import Conflict, DomainError, Forbidden, Invalid, NotFound
from growthos.core.ratelimit import hit
from growthos.core.security import read_token
from growthos.models import Campaign, MediaAsset, MediaJob, SocialPost
from growthos.routers.deps import Db, Me, Principal, account, client_ip, dump, need, principal
from growthos.services import (
    ai_media,
    autopilot,
    creative,
    meta_connect,
    meta_policy,
    requested_post,
    social,
    social_report,
)
from growthos.services import campaigns as camp
from growthos.services.common import audit, get_or_404, get_org
from growthos.services.content import PlannedPost, PostDesign

router = APIRouter(tags=["Facebook and Instagram"])
Marketer = Annotated[Principal, Depends(need("campaigns"))]
Approver = Annotated[Principal, Depends(need("approve"))]
Admin = Annotated[Principal, Depends(need("settings"))]
NONCE = "gos_meta"
POST = ("id", "campaign_id", "platform", "format", "status", "caption", "hashtags", "design", "alt_text", "media_id", "media_job_id", "scheduled_at", "published_at", "permalink", "error", "metrics", "simulated")


@router.get("/social")
def overview(db: Db, _: Me) -> dict[str, Any]:
    p, org = autopilot.saved_policy(db), get_org(db)
    brand = creative.brand_of(db)
    return {"connection": meta_connect.state(db), "policy": autopilot.terms(p), "policy_text": autopilot.describe(p), "in_force": autopilot.permission(db) is not None, "paused": org.automation_paused,
            "added_this_month": autopilot.scaled_this_month(db), "budget": {"limit": camp.budget_month(db).marketing_limit, "committed": camp.committed(db)},
            "brand": {**brand.__dict__}, "ai_media": ai_media.state(db), "photos": [dump(m, "id", "name", "width", "height", "created_at") for m in db.scalars(select(MediaAsset).where(MediaAsset.kind == "photo").order_by(MediaAsset.created_at.desc()).limit(60))]}


@router.get("/social/results")
def results(db: Db, _: Me, days: int = 30) -> dict[str, Any]:
    return social_report.results(db, min(max(days, 7), 90))


# ---------------------------------------------------------------- calendar


def show(db: Session, posts: list[SocialPost]) -> list[dict[str, Any]]:
    names = {c.id: c for c in db.scalars(select(Campaign).where(Campaign.id.in_({p.campaign_id for p in posts})))} if posts else {}
    return [dump(p, *POST, plan=names[p.campaign_id].name, plan_status=names[p.campaign_id].status, timing=names[p.campaign_id].content.get("timing", "")) for p in posts]


@router.get("/social/posts")
def posts(db: Db, _: Me, back: int = 14, ahead: int = 90) -> list[dict[str, Any]]:
    t = now(db)
    return show(db, list(db.scalars(select(SocialPost).where(SocialPost.status != "cancelled", SocialPost.scheduled_at.between(t - timedelta(days=min(back, 90)), t + timedelta(days=min(ahead, 90))))
                                    .order_by(SocialPost.scheduled_at, SocialPost.platform).limit(400))))


class PlanIn(BaseModel):
    theme: str = Field(min_length=5, max_length=300)
    posts: int = Field(default=4, ge=1, le=12)
    posts_per_week: int = Field(default=4, ge=1, le=14)
    reels: int = Field(default=1, ge=0, le=3)
    platforms: list[Literal["facebook", "instagram"]] = Field(default=["facebook", "instagram"], min_length=1, max_length=2)


@router.post("/social/plans")
def make_plan(body: PlanIn, db: Db, p: Marketer) -> dict[str, Any]:
    """Write, draw and time a set of posts, then ask for approval. Nothing is published yet."""
    hit(f"plan:{p.org_id}", 10, 3600)
    c = social.plan_with_ai(db, theme=body.theme, count=body.posts, per_week=body.posts_per_week, reels=body.reels, platforms=list(body.platforms))
    a = camp.request_approval(db, c, by=p.name)
    audit(db, p.name, "campaign.created", c, channel=c.channel)
    return {"campaign_id": c.id, "approval_id": a.id}


class PostIn(BaseModel):
    request: str = Field(min_length=3, max_length=2500)
    photo_id: uuid.UUID | None = None


@router.post("/social/posts")
def ask_for_post(body: PostIn, db: Db, p: Marketer) -> dict[str, Any]:
    """Prepare exactly one post from the owner's own instruction, then ask for approval. Nothing is published yet."""
    hit(f"plan:{p.org_id}", 30, 3600)
    made = requested_post.prepare(db, get_llm(org_mode(db)), request=body.request, photo_id=body.photo_id)
    a = camp.request_approval(db, made.campaign, by=p.name)
    audit(db, p.name, "campaign.created", made.campaign, channel="social")
    return {"campaign_id": made.campaign.id, "approval": dump(a, "id", "summary", "payload"), "own_words": made.own_words, "time_from": made.time_from}


@router.get("/social/design-schema")
def design_schema(_: Me) -> dict[str, Any]:
    """The rules for a picture or reel, so the editor can draw its form from them."""
    return PostDesign.model_json_schema()


class MakeIn(BaseModel):
    format: Literal["image", "reel"] = "image"
    design: PostDesign


@router.post("/social/media/make")
def make_media(body: MakeIn, db: Db, p: Marketer) -> dict[str, Any]:
    """Make a picture or video to look at before it is used. Returns the finished one, or the order to wait for."""
    hit(f"make:{p.org_id}", 40, 3600)
    design = body.design.model_dump()
    meta_policy.require(meta_policy.post_problems("", [], design))
    PlannedPost(platforms=["facebook"], format=body.format, caption="..", design=body.design)
    got = social.make_media(db, body.format, design)
    return {"media_id": None, "job_id": got.id} if isinstance(got, MediaJob) else {"media_id": got.id, "job_id": None}


@router.get("/social/media/jobs/{jid}")
def media_job(jid: uuid.UUID, db: Db, _: Me) -> dict[str, Any]:
    j = get_or_404(db, MediaJob, jid, "Order")
    return dump(j, "id", "kind", "seconds", "status", "error", "ordered_at")


@router.post("/social/media/jobs/{jid}/retry")
def retry_media(jid: uuid.UUID, db: Db, p: Marketer) -> dict[str, bool]:
    hit(f"make:{p.org_id}", 40, 3600)
    j = db.scalar(select(MediaJob).where(MediaJob.id == jid).with_for_update())
    ai_media.restart(db, j or get_or_404(db, MediaJob, jid, "Order"))
    return {"ok": True}


class AiMediaIn(BaseModel):
    pictures: bool
    videos: bool


@router.put("/social/ai-media")
def save_ai_media(body: AiMediaIn, db: Db, p: Marketer) -> dict[str, bool]:
    org = get_org(db)
    org.settings = {**org.settings, "ai_media": body.model_dump()}
    audit(db, p.name, "ai_media.updated", None, **body.model_dump())
    return {"ok": True}


class PostEdit(BaseModel):
    caption: str | None = Field(default=None, min_length=2, max_length=1800)
    hashtags: list[str] | None = Field(default=None, max_length=8)
    alt_text: str | None = Field(default=None, max_length=400)
    design: PostDesign | None = None
    scheduled_at: datetime | None = None

    @field_validator("scheduled_at")
    @classmethod
    def _zone(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("Include a time zone")
        return v


def _post(db: Session, pid: uuid.UUID) -> SocialPost:
    p = db.scalar(select(SocialPost).where(SocialPost.id == pid).with_for_update())
    return p or get_or_404(db, SocialPost, pid, "Post")


@router.patch("/social/posts/{pid}")
def edit_post(pid: uuid.UUID, body: PostEdit, db: Db, p: Marketer) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True)
    row = social.edit_post(db, _post(db, pid), changes, may_approve=p.can("approve"), actor=p.name)
    return show(db, [row])[0]


@router.delete("/social/posts/{pid}")
def cancel_post(pid: uuid.UUID, db: Db, p: Marketer) -> dict[str, bool]:
    social.cancel_post(db, _post(db, pid), actor=p.name)
    return {"ok": True}


# ---------------------------------------------------------------- standing permission


@router.put("/social/autopilot")
def save_policy(body: autopilot.Policy, db: Db, p: Approver) -> dict[str, Any]:
    limit = camp.budget_month(db).marketing_limit
    if body.enabled and body.scale and body.scale_limit > limit:
        raise Invalid("The limit for increases cannot be more than your monthly marketing budget")
    autopilot.save_policy(db, body, user_id=p.user_id, actor=p.name)
    return {"policy_text": autopilot.describe(body)}


# ---------------------------------------------------------------- brand and photos


class BrandIn(BaseModel):
    primary: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    handle: str = Field(default="", max_length=60)
    logo_id: str = Field(default="", max_length=40)


@router.put("/social/brand")
def save_brand(body: BrandIn, db: Db, p: Marketer) -> dict[str, bool]:
    if body.logo_id:
        get_or_404(db, MediaAsset, body.logo_id, "Logo")
    org = get_org(db)
    org.settings = {**org.settings, "brand": {**body.model_dump(), "primary": body.primary.lower(), "accent": body.accent.lower()}}
    audit(db, p.name, "brand.updated")
    return {"ok": True}


@router.post("/social/media")
def upload(file: UploadFile, db: Db, p: Marketer, kind: Literal["photo", "logo"] = "photo", name: str = "") -> dict[str, Any]:
    hit(f"upload:{p.org_id}", 60, 3600)
    raw = file.file.read(creative.MAX_UPLOAD + 1)
    m = creative.upload(db, kind, raw, name[:120] or file.filename or "")
    audit(db, p.name, "media.uploaded", m, kind=kind)
    return dump(m, "id", "name", "width", "height")


@router.delete("/social/media/{mid}")
def remove_photo(mid: uuid.UUID, db: Db, p: Marketer) -> dict[str, bool]:
    m = get_or_404(db, MediaAsset, mid, "Photo")
    if m.kind != "photo":
        raise Conflict("Only uploaded photos can be removed")
    if db.scalar(select(func.count()).select_from(SocialPost).where(SocialPost.status.in_(social.OPEN), SocialPost.design["image"]["photo_id"].astext == str(mid))):
        raise Conflict("This photo is used in a post that has not been published yet")
    db.delete(m)
    audit(db, p.name, "media.removed", None, id=str(mid))
    return {"ok": True}


def _serve(request: Request, m: MediaAsset, cache: str) -> Response:
    """Send a picture or video. Browsers and Meta both ask for parts of a video."""
    data = bytes(m.data)
    head = {"Accept-Ranges": "bytes", "Cache-Control": cache, "ETag": f'"{hashlib.sha256(m.id.bytes).hexdigest()[:24]}"', "Content-Security-Policy": "default-src 'none'; sandbox"}
    asked = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", ""))
    if asked and any(asked.groups()):
        a, b = asked.groups()
        start = int(a) if a else max(0, len(data) - int(b))
        end = min(int(b), len(data) - 1) if a and b else len(data) - 1
        if start >= len(data) or start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{len(data)}"})
        return Response(data[start:end + 1], 206, {**head, "Content-Range": f"bytes {start}-{end}/{len(data)}"}, m.mime)
    return Response(data, 200, head, m.mime)


@router.get("/social/media/{mid}")
def media(mid: uuid.UUID, request: Request, db: Db, _: Me) -> Response:
    m = get_or_404(db, MediaAsset, mid, "Picture")
    if m.kind == "source":  # straight from the AI, without the label that says so
        raise NotFound("Not found")
    return _serve(request, m, "private, max-age=86400, immutable")


@router.get("/social/media/{mid}/still")
def still(mid: uuid.UUID, db: Db, _: Me) -> Response:
    """The opening picture of a reel, for lists."""
    m = get_or_404(db, MediaAsset, mid, "Picture")
    if not m.poster:
        raise NotFound("Not found")
    return Response(m.poster, 200, {"Cache-Control": "private, max-age=86400, immutable", "Content-Security-Policy": "default-src 'none'; sandbox"}, "image/jpeg")


@router.api_route("/public/media/{token}", methods=["GET", "HEAD"], include_in_schema=False)
def public_media(token: str, request: Request) -> Response:
    """Where Meta fetches a picture or video from. The link is signed, and only finished artwork is served."""
    hit(f"media:{client_ip(request)}", 300)
    value = read_token("media", token)
    with tenant_session(uuid.UUID(value[:32])) as db:
        m = db.scalar(select(MediaAsset).where(MediaAsset.id == uuid.UUID(value[32:]), or_(MediaAsset.kind == "image", MediaAsset.kind == "reel")))
        if m is None:
            raise NotFound("Not found")
        return _serve(request, m, "public, max-age=86400, immutable")


# ---------------------------------------------------------------- connecting Meta accounts


@router.post("/social/connect")
def connect(res: Response, db: Db, p: Admin) -> dict[str, str]:
    url, nonce = meta_connect.begin(db, p.user_id)
    res.set_cookie(NONCE, nonce, max_age=meta_connect.SIGN_IN_WITHIN, httponly=True, samesite="lax", secure=get_settings().public_web_url.startswith("https"), path="/api/social/connect")
    return {"url": url}


@router.get("/social/connect/callback", include_in_schema=False)
def callback(request: Request, state: str = "", code: str = "", error: str = "", gos_meta: Annotated[str, Cookie()] = "") -> RedirectResponse:
    """Facebook sends the owner's browser back here. The same browser, person and business must have started it."""
    outcome = "choose"
    try:
        org_id, user_id = meta_connect.read_state(state, gos_meta)
        who = account(request)
        if who.user_id != user_id:
            raise Forbidden("Someone else started this sign-in")
        with tenant_session(org_id) as db:
            _still_admin(db, request, who, org_id)
            if error or not code:
                outcome = "cancelled"
            else:
                meta_connect.finish(db, code)
    except Invalid:
        outcome = "nopage"
    except Forbidden:
        outcome = "expired"
    except DomainError:
        outcome = "failed"
    res = RedirectResponse(f"{get_settings().public_web_url}/social?connect={outcome}", 303)
    res.delete_cookie(NONCE, path="/api/social/connect")
    return res


def _still_admin(db: Session, request: Request, who: Any, org_id: uuid.UUID) -> None:
    p = principal(request, who)
    if p.org_id != org_id or not p.can("settings"):
        raise Forbidden("Switch back to the business you were connecting")


class Choice(BaseModel):
    page_id: str = Field(min_length=1, max_length=40)
    ad_account_id: str = Field(default="", max_length=40)
    lead_form_id: str = Field(default="", max_length=40)


@router.put("/social/connect")
def choose(body: Choice, db: Db, p: Admin) -> dict[str, Any]:
    return {"todo": meta_connect.choose(db, **body.model_dump(), actor=p.name)}


@router.post("/webhooks/meta/deauthorize", tags=["Webhooks"])
def deauthorize(signed_request: Annotated[str, Form(max_length=5000)]) -> dict[str, bool]:
    meta_connect.forget(meta_connect.signed_user(signed_request))
    return {"ok": True}


@router.post("/webhooks/meta/delete-data", tags=["Webhooks"])
def delete_data(signed_request: Annotated[str, Form(max_length=5000)]) -> dict[str, str]:
    """Facebook's data deletion request. The connection is all we hold about that person, and it goes at once."""
    meta_connect.forget(meta_connect.signed_user(signed_request))
    code = secrets.token_hex(8)
    return {"url": f"{get_settings().public_web_url}/api/public/meta-deletion/{code}", "confirmation_code": code}


@router.get("/public/meta-deletion/{code}", response_class=PlainTextResponse, include_in_schema=False)
def deletion_status(code: str) -> str:
    return f"The Facebook connection was deleted when Facebook sent the request. Checked {datetime.now(UTC):%d %B %Y}."
