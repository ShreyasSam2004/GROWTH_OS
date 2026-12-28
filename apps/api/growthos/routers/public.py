"""Unauthenticated endpoints: published pages, enquiry forms, the chat widget, unsubscribe and webhooks.

The organisation always comes from a public key, a published slug or a signed token, never from a
client-supplied organisation id.
"""
import json
import secrets
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from growthos.agent import sales
from growthos.config import get_settings
from growthos.core.db import system_session, tenant_session
from growthos.core.errors import Forbidden, NotFound
from growthos.core.ratelimit import hit
from growthos.core.security import make_token, read_token, verify_signature, verify_timestamped_signature
from growthos.industries.base import get_industry
from growthos.models import (
    Campaign,
    Conversation,
    Integration,
    LandingPage,
    Lead,
    Message,
    Organization,
    ReferralLink,
    WebhookEvent,
)
from growthos.routers.deps import client_ip, dump
from growthos.services.common import get_org
from growthos.services.leads import capture_lead, suppress
from growthos.services.messaging import get_conversation, receive_email
from growthos.worker.jobs import enqueue

router = APIRouter()
CONSENT = "I agree that {org} may contact me about this enquiry using the details I gave."
CONSENT_TA = "நான் கொடுத்த விவரங்களைப் பயன்படுத்தி இந்த விசாரணை தொடர்பாக {org} என்னைத் தொடர்பு கொள்ள ஒப்புக்கொள்கிறேன்."


def org_by(**where: str) -> tuple[uuid.UUID, str]:
    col, value = next(iter(where.items()))
    with system_session() as db:
        row = db.execute(select(Organization.id, Organization.name).where(getattr(Organization, col) == value, Organization.onboarded_at.is_not(None))).first()
    if row is None:
        raise NotFound("Page not found")
    return row[0], row[1]


def _estimator(industry: str) -> dict[str, Any] | None:
    e = get_industry(industry).estimator
    return {"title": e.title, "fields": [vars(f) for f in e.fields]} if e else None


# ---------------------------------------------------------------- pages


@router.get("/public/pages/{org_slug}/{slug}", tags=["Public"])
def page(org_slug: str, slug: str, request: Request, c: str = "", count: bool = True) -> dict[str, Any]:
    hit(f"page:{client_ip(request)}", 120)
    org_id, name = org_by(slug=org_slug)
    with tenant_session(org_id) as db:
        p = db.scalar(select(LandingPage).where(LandingPage.slug == slug, LandingPage.status == "published"))
        if p is None:
            raise NotFound("Page not found")
        if count:
            db.execute(update(LandingPage).where(LandingPage.id == p.id).values(views=LandingPage.views + 1))
        org = get_org(db)
        return dump(p, "title", "content", "language", "kind", org={"name": name, "slug": org.slug, "widget_key": org.widget_key, "demo": org.mode == "demo"},
                    estimator=_estimator(org.industry) if p.content.get("show_estimator") else None, consent=(CONSENT_TA if p.language == "ta" else CONSENT).format(org=name))


@router.get("/public/sitemap", tags=["Public"])
def sitemap() -> list[dict[str, Any]]:
    """Published pages of live businesses. Demo pages are kept out of search engines."""
    with system_session() as db:
        rows = db.execute(select(Organization.slug, LandingPage.slug, LandingPage.published_at).join(LandingPage, LandingPage.org_id == Organization.id)
                          .where(LandingPage.status == "published", Organization.mode == "live").limit(5000)).all()
    return [{"path": f"/p/{o}/{s}", "updated": d} for o, s, d in rows]


class FormIn(BaseModel):
    org: str = Field(max_length=80)
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(default="", max_length=30)
    email: str = Field(default="", max_length=200)
    locality: str = Field(default="", max_length=100)
    city: str = Field(default="", max_length=100)
    message: str = Field(default="", max_length=2000)
    timeline: str = Field(default="", max_length=100)
    attributes: dict[str, str | float] = Field(default_factory=dict, max_length=10)
    consent: bool
    whatsapp: bool = False
    language: Literal["en", "ta"] = "en"
    campaign_id: str = Field(default="", max_length=40)
    referral: str = Field(default="", max_length=40)
    company_url: str = Field(default="", max_length=200)  # honeypot: people never see this field


@router.post("/public/leads", tags=["Public"])
def submit_form(body: FormIn, request: Request) -> dict[str, bool]:
    hit(f"form:{client_ip(request)}", 8, 600)
    if body.company_url:
        return {"ok": True}  # a bot filled the hidden field; do not tell it
    if not body.consent:
        raise Forbidden("Please agree to be contacted so we can reply")
    org_id, name = org_by(slug=body.org)
    with tenant_session(org_id) as db:
        campaign_id, source = None, "landing_page"
        link = db.scalar(select(ReferralLink).where(ReferralLink.code == body.referral)) if body.referral else None
        if link:
            campaign_id, source = link.campaign_id, "referral"
        elif body.campaign_id:
            try:
                campaign_id = db.scalar(select(Campaign.id).where(Campaign.id == uuid.UUID(body.campaign_id)))
            except ValueError:
                campaign_id = None
        lead, _ = capture_lead(db, {"type": "b2c", **{k: getattr(body, k) for k in ("name", "phone", "email", "locality", "city", "timeline", "language")}, "campaign_id": campaign_id, "source": source,
                                    "attributes": {k[:40]: v for k, v in body.attributes.items()}},
                               consent={"phone": bool(body.phone), "email": bool(body.email), "whatsapp": body.whatsapp and bool(body.phone)}, wording=CONSENT.format(org=name), requirement=body.message)
        if link and link.referrer_lead_id:
            lead.attributes = {**lead.attributes, "referred_by": str(link.referrer_lead_id)}
    return {"ok": True}


class EstimateIn(BaseModel):
    org: str = Field(max_length=80)
    inputs: dict[str, str | float | None] = Field(max_length=10)


@router.post("/public/estimate", tags=["Public"])
def estimate(body: EstimateIn, request: Request) -> dict[str, Any]:
    hit(f"estimate:{client_ip(request)}", 60)
    org_id, _ = org_by(slug=body.org)
    with tenant_session(org_id) as db:
        org = get_org(db)
        e = get_industry(org.industry).estimator
        if e is None:
            raise NotFound("No calculator is available")
        return e.compute(dict(body.inputs), org.settings.get("assumptions") or {})


@router.get("/public/referral/{code}", tags=["Public"])
def referral(code: str, request: Request) -> dict[str, Any]:
    hit(f"ref:{client_ip(request)}", 60)
    with system_session() as db:
        org_id = db.scalar(select(ReferralLink.org_id).where(ReferralLink.code == code))
    if org_id is None:
        raise NotFound("This referral link is not valid")
    with tenant_session(org_id) as db:
        link = db.scalar(select(ReferralLink).where(ReferralLink.code == code).with_for_update())
        c = db.get(Campaign, link.campaign_id) if link else None
        if link is None or c is None or c.status != "active":
            raise NotFound("This referral programme has ended")
        link.clicks += 1
        org = get_org(db)
        ref = db.get(Lead, link.referrer_lead_id) if link.referrer_lead_id else None
        return {"org": {"name": org.name, "slug": org.slug, "widget_key": org.widget_key, "demo": org.mode == "demo"}, "content": dict(c.content),
                "referrer": ref.name.split()[0] if ref and ref.type == "b2c" else None, "consent": CONSENT.format(org=org.name)}


# ---------------------------------------------------------------- unsubscribe


@router.get("/public/unsubscribe/{token}", tags=["Public"])
def unsubscribe_info(token: str) -> dict[str, str]:
    """Opening the link changes nothing, because mail scanners open links too."""
    with system_session() as db:
        row = db.execute(select(Organization.name, Message.to_address).join(Message, Message.org_id == Organization.id).where(Message.id == uuid.UUID(read_token("unsub", token)))).first()
    if row is None:
        raise NotFound("This link has expired")
    user, _, domain = row[1].partition("@")
    return {"org": row[0], "address": f"{user[:2]}***@{domain}"}


@router.post("/public/unsubscribe/{token}", tags=["Public"])
def unsubscribe(token: str) -> dict[str, bool]:
    """Also serves RFC 8058 one-click requests from mail providers."""
    mid = uuid.UUID(read_token("unsub", token))
    with system_session() as db:
        org_id = db.scalar(select(Message.org_id).where(Message.id == mid))
    if org_id is None:
        raise NotFound("This link has expired")
    with tenant_session(org_id) as db:
        suppress(db, "email", db.get_one(Message, mid).to_address, "unsubscribed")
    return {"ok": True}


# ---------------------------------------------------------------- chat widget


class ChatStart(BaseModel):
    key: str = Field(max_length=60)
    language: Literal["en", "ta"] = "en"
    campaign_id: str = Field(default="", max_length=40)


GREETING = {"en": "Hello! I am the assistant for {org}. Ask me anything, or tell me what you need. A person from the team can join at any time.",
            "ta": "வணக்கம்! நான் {org} நிறுவனத்தின் உதவியாளர். என்ன வேண்டும் என்று சொல்லுங்கள். எங்கள் குழுவினர் எப்போது வேண்டுமானாலும் இணைவார்கள்."}


@router.post("/public/chat", tags=["Public"])
def start_chat(body: ChatStart, request: Request) -> dict[str, Any]:
    hit(f"chat:{client_ip(request)}", 20, 600)
    org_id, name = org_by(widget_key=body.key)
    visitor = secrets.token_urlsafe(18)
    with tenant_session(org_id) as db:
        campaign_id = None
        if body.campaign_id:
            try:
                campaign_id = db.scalar(select(Campaign.id).where(Campaign.id == uuid.UUID(body.campaign_id)))
            except ValueError:
                campaign_id = None
        conv = get_conversation(db, channel="web", external_id=visitor, campaign_id=campaign_id, language=body.language)
        demo = get_org(db).mode == "demo"
        cid = conv.id
    return {"token": make_token("chat", f"{org_id.hex}{cid.hex}"), "org": name, "demo": demo, "greeting": GREETING[body.language].format(org=name)}


def _chat(token: str) -> tuple[uuid.UUID, uuid.UUID]:
    v = read_token("chat", token)
    return uuid.UUID(v[:32]), uuid.UUID(v[32:])


class ChatMessage(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    id: str = Field(min_length=8, max_length=64)


@router.post("/public/chat/message", tags=["Public"])
def chat_message(body: ChatMessage, request: Request, x_chat_token: Annotated[str, Header()]) -> dict[str, Any]:
    org_id, cid = _chat(x_chat_token)
    hit(f"chatmsg:{cid}", 20, 60)
    hit(f"chatip:{client_ip(request)}", 60, 60)
    with tenant_session(org_id) as db:
        conv = db.scalar(select(Conversation).where(Conversation.id == cid).with_for_update())  # one message at a time keeps answers in order
        if conv is None:
            raise NotFound("This conversation has ended")
        sales.handle_message(db, conv, body.text, external_id=f"{cid}:{body.id}")
        sales.schedule_inbound_followup(db, conv)
    return _transcript(org_id, cid)


@router.get("/public/chat/messages", tags=["Public"])
def chat_messages(request: Request, x_chat_token: Annotated[str, Header()]) -> dict[str, Any]:
    org_id, cid = _chat(x_chat_token)
    hit(f"chatpoll:{cid}", 60, 60)
    return _transcript(org_id, cid)


def _transcript(org_id: uuid.UUID, cid: uuid.UUID) -> dict[str, Any]:
    with tenant_session(org_id) as db:
        conv = db.get(Conversation, cid)
        rows = db.scalars(select(Message).where(Message.conversation_id == cid, Message.status != "draft").order_by(Message.at, Message.created_at).limit(200))
        return {"status": conv.status if conv else "closed", "messages": [dump(m, "id", "sender", "body", "at") for m in rows]}


# ---------------------------------------------------------------- webhooks


def store_event(provider: str, external_id: str, payload: dict[str, Any], config_key: str, config_value: str) -> bool:
    """Record a verified event once and queue it. Returns False for unknown accounts and duplicates."""
    with system_session() as db:
        org_id = db.scalar(select(Integration.org_id).join(Organization, Organization.id == Integration.org_id).where(
            Integration.provider == ("whatsapp" if provider.startswith("whatsapp") else "meta_ads"), Integration.config[config_key].astext == config_value,
            Integration.credentials.is_not(None), Organization.mode == "live").limit(1))
    if org_id is None:
        return False
    with tenant_session(org_id) as db:
        eid = db.execute(insert(WebhookEvent).values(org_id=org_id, provider=provider, external_id=external_id, payload=payload).on_conflict_do_nothing().returning(WebhookEvent.id)).scalar()
        if eid:
            enqueue(db, "process_webhook", eid)
    return eid is not None


@router.get("/webhooks/meta", tags=["Webhooks"], response_class=PlainTextResponse)
def meta_verify(mode: Annotated[str, Query(alias="hub.mode")] = "", token: Annotated[str, Query(alias="hub.verify_token")] = "", challenge: Annotated[str, Query(alias="hub.challenge", max_length=200)] = "") -> str:
    expected = get_settings().meta_verify_token
    if mode != "subscribe" or not expected or not secrets.compare_digest(token.encode(), expected.encode()):
        raise Forbidden("Verification failed")
    return challenge


async def _body(request: Request) -> bytes:
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise Forbidden("Request too large")
    return raw


@router.post("/webhooks/meta", tags=["Webhooks"])
async def meta_webhook(request: Request, x_hub_signature_256: Annotated[str, Header()] = "") -> dict[str, int]:
    """WhatsApp messages and Meta lead forms. The signature covers the raw bytes."""
    raw = await _body(request)
    if not verify_signature(get_settings().meta_app_secret, raw, x_hub_signature_256):
        raise Forbidden("Invalid signature")
    from fastapi.concurrency import run_in_threadpool

    return {"accepted": await run_in_threadpool(_meta_events, json.loads(raw))}


def _meta_events(data: dict[str, Any]) -> int:
    n = 0
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            v = change.get("value") or {}
            if change.get("field") == "leadgen" and v.get("leadgen_id"):
                n += store_event("meta_lead", str(v["leadgen_id"]), {"leadgen_id": str(v["leadgen_id"])}, "page_id", str(v.get("page_id") or entry.get("id")))
            elif change.get("field") == "messages":
                number = str((v.get("metadata") or {}).get("phone_number_id", ""))
                names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in v.get("contacts", [])}
                for m in v.get("messages", []):
                    text = (m.get("text") or {}).get("body") or (m.get("button") or {}).get("text") or ""
                    n += store_event("whatsapp", m["id"], {"id": m["id"], "from": m["from"], "name": names.get(m["from"], ""), "text": text[:4000]}, "phone_number_id", number)
                for s in v.get("statuses", []):
                    err = "; ".join(e.get("title", "") for e in s.get("errors", []))
                    n += store_event("whatsapp_status", f"{s['id']}:{s['status']}", {"id": s["id"], "status": s["status"], "error": err}, "phone_number_id", number)
    return n


class EmailEvent(BaseModel):
    """Provider-neutral inbound email, for relays that can call a webhook instead of IMAP polling."""
    id: str = Field(max_length=300)
    in_reply_to: list[str] = Field(max_length=30)
    sender: str = Field(max_length=300)
    text: str = Field(max_length=20000)
    bounce: bool = False
    auto_reply: bool = False


@router.post("/webhooks/email/{org_slug}", tags=["Webhooks"])
async def email_webhook(org_slug: str, request: Request, x_timestamp: Annotated[str, Header()] = "", x_signature: Annotated[str, Header()] = "") -> dict[str, str]:
    raw = await _body(request)
    if not verify_timestamped_signature(get_settings().email_webhook_secret, raw, x_timestamp, x_signature):
        raise Forbidden("Invalid signature")
    from fastapi.concurrency import run_in_threadpool

    return {"outcome": await run_in_threadpool(_email_event, org_slug, EmailEvent.model_validate_json(raw))}


def _email_event(slug: str, e: EmailEvent) -> str:
    from growthos.services.inbound import suggest_email_reply

    org_id, _ = org_by(slug=slug)
    with tenant_session(org_id) as db:
        outcome = receive_email(db, refs=e.in_reply_to, from_addr=e.sender, text=e.text, external_id=e.id, bounce=e.bounce, auto=e.auto_reply)
        if outcome == "reply" and (m := db.scalar(select(Message).where(Message.idempotency_key == f"in:{e.id}"))) and m.conversation_id:
            suggest_email_reply(db, m.conversation_id)
        return outcome


