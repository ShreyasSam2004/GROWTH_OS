"""Connecting a business to its Facebook Page, Instagram account and ad account with Facebook Login.

The owner signs in at Facebook, never here. What comes back is held encrypted for half an hour while they choose
which Page and ad account to use, and only then replaces the connection in use.
"""
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.adapters import meta
from growthos.adapters.registry import org_mode
from growthos.config import get_settings
from growthos.core.db import org_of, system_session, utcnow
from growthos.core.errors import DomainError, Forbidden, Invalid
from growthos.core.security import decrypt_json, encrypt_json, make_token, read_token
from growthos.models import Integration
from growthos.services import social
from growthos.services.common import activity, audit

log = logging.getLogger(__name__)
PENDING, CHOOSE_WITHIN, SIGN_IN_WITHIN = "meta_pending", timedelta(minutes=30), 900
EXPIRES_SOON = timedelta(days=10)
NEEDED = {"publish": ("pages_show_list", "pages_manage_posts", "pages_read_engagement"), "instagram": ("instagram_basic", "instagram_content_publish"),
          "ads": ("ads_management", "ads_read", "pages_manage_ads", "leads_retrieval")}


def available() -> bool:
    s = get_settings()
    return bool(s.meta_app_id and s.meta_app_secret)


def redirect_uri() -> str:
    return f"{get_settings().public_web_url}/api/social/connect/callback"


def begin(db: Session, user_id: uuid.UUID) -> tuple[str, str]:
    """The address to send the owner to, and a one-time value their browser must bring back."""
    if org_mode(db) == "demo":
        raise Invalid("Demo mode never uses real accounts. Create a live business to connect Facebook and Instagram.")
    if not available():
        raise Invalid("Sign-in with Facebook is not set up on this server. Ask your administrator to set META_APP_ID and META_APP_SECRET, or paste an access token in Integrations.")
    nonce = secrets.token_urlsafe(24)
    state = make_token("meta-connect", f"{org_of(db).hex}{user_id.hex}{int(time.time()) + SIGN_IN_WITHIN}:{hashlib.sha256(nonce.encode()).hexdigest()}")
    return meta.login_url(redirect_uri(), state), nonce


def read_state(state: str, nonce: str) -> tuple[uuid.UUID, uuid.UUID]:
    """Who started this sign-in. Refuses a link that someone else began, which is how accounts get swapped."""
    value = read_token("meta-connect", state)
    until, _, digest = value[64:].partition(":")
    if not nonce or not hmac.compare_digest(hashlib.sha256(nonce.encode()).hexdigest(), digest) or int(until) < time.time():
        raise Forbidden("This sign-in link is no longer valid. Start again.")
    return uuid.UUID(value[:32]), uuid.UUID(value[32:64])


def finish(db: Session, code: str) -> None:
    token, expires = meta.exchange_code(code, redirect_uri())
    who, allowed = meta.identity(token), meta.granted(token)
    found = meta.pages(token)
    if not found:
        raise Invalid("Facebook did not share a Page with GrowthOS. Start again and select your business Page when Facebook asks.")
    data = {"access_token": token, "expires_at": expires.isoformat() if expires else "", "meta_user_id": who, "granted": [k for k, ok in allowed.items() if ok], "pages": found, "ad_accounts": meta.ad_accounts(token),
            "until": (utcnow() + CHOOSE_WITHIN).isoformat()}
    row = _row(db, PENDING) or Integration(org_id=org_of(db), provider=PENDING)
    row.credentials, row.config = encrypt_json(data), {}
    db.add(row)
    db.flush()


def _row(db: Session, provider: str) -> Integration | None:
    return db.scalar(select(Integration).where(Integration.provider == provider))


def pending(db: Session) -> dict[str, Any] | None:
    row = _row(db, PENDING)
    if row is None or not row.credentials:
        return None
    data = decrypt_json(row.credentials)
    if datetime.fromisoformat(data["until"]) < utcnow():
        db.delete(row)
        db.flush()
        return None
    return data


def missing(granted: list[str]) -> dict[str, list[str]]:
    return {k: [p for p in need if p not in granted] for k, need in NEEDED.items() if any(p not in granted for p in need)}


def choices(db: Session) -> dict[str, Any] | None:
    """What the owner may choose from. Tokens stay on the server."""
    data = pending(db)
    if data is None:
        return None
    return {"pages": [{k: p[k] for k in ("id", "name", "instagram_id", "instagram_name")} for p in data["pages"]], "ad_accounts": data["ad_accounts"], "missing": missing(data["granted"])}


def choose(db: Session, *, page_id: str, ad_account_id: str, lead_form_id: str, actor: str) -> list[str]:
    """Use the chosen Page and ad account. Returns anything the owner still has to do."""
    data = pending(db)
    if data is None:
        raise Invalid("This sign-in has expired. Connect again.")
    page = next((p for p in data["pages"] if p["id"] == page_id), None)
    if page is None:
        raise Invalid("Choose one of the Pages you shared")
    account = ad_account_id.strip().removeprefix("act_")
    if account and not account.isdigit():
        raise Invalid("The ad account ID has digits only")
    if account and data["ad_accounts"] and account not in {a["id"] for a in data["ad_accounts"]}:
        raise Invalid("Choose one of the ad accounts you shared")
    if lead_form_id and not lead_form_id.strip().isdigit():
        raise Invalid("The lead form ID has digits only")
    config = {"page_id": page["id"], "ad_account_id": account, "lead_form_id": lead_form_id.strip(), "instagram_id": page["instagram_id"], "page_name": page["name"], "instagram_name": page["instagram_name"],
              "ad_account_name": next((a["name"] for a in data["ad_accounts"] if a["id"] == account), ""), "connected_with": "facebook_login", "expires_at": data["expires_at"], "meta_user_id": data["meta_user_id"]}
    creds = {**{k: v for k, v in config.items() if v}, "access_token": data["access_token"], "page_access_token": page["access_token"]}
    todo = []
    try:
        meta.subscribe_to_leads(page["id"], page["access_token"])
    except DomainError as e:
        log.warning("lead notifications not switched on: %s", e.code)
        todo.append("Facebook did not switch on lead notifications for this Page, so new leads from adverts will not arrive. Reconnect and accept every permission.")
    if not page["instagram_id"]:
        todo.append("No Instagram business account is linked to this Page, so only Facebook posts can be published.")
    if not account:
        todo.append("Without an ad account, only free posts can be published.")
    elif not lead_form_id:
        todo.append("Adverts need a lead form. Create one in Meta Business Suite and add its ID.")
    row = _row(db, "meta_ads") or Integration(org_id=org_of(db), provider="meta_ads")
    row.credentials, row.config, row.status, row.last_error, row.last_tested_at = encrypt_json(creds), config, "connected", "", utcnow()
    db.add(row)
    if waiting := _row(db, PENDING):
        db.delete(waiting)
    audit(db, actor, "integration.saved", None, provider="meta_ads", page=page["name"], ad_account=account)
    activity(db, "campaign", f"Connected {page['name']} on Facebook" + (f" and @{page['instagram_name']} on Instagram" if page["instagram_name"] else ""), actor="human")
    db.flush()
    return todo


def release(db: Session, row: Integration) -> None:
    """Tell Facebook to cancel our access, unless the same person has another business connected here."""
    if row.provider != "meta_ads" or row.config.get("connected_with") != "facebook_login" or not row.credentials:
        return
    with system_session() as other:
        shared = other.scalar(select(Integration.id).where(Integration.id != row.id, Integration.provider == "meta_ads", Integration.config["meta_user_id"].astext == str(row.config.get("meta_user_id"))).limit(1))
    if shared:
        return
    try:
        meta.revoke(decrypt_json(row.credentials)["access_token"])
    except DomainError as e:
        log.warning("Facebook did not confirm the disconnection: %s", e.code)


def state(db: Session) -> dict[str, Any]:
    """What is connected and what still stands in the way, without any secret."""
    demo, row = org_mode(db) == "demo", _row(db, "meta_ads")
    cfg = dict(row.config) if row and row.credentials else {}
    expires = datetime.fromisoformat(cfg["expires_at"]) if cfg.get("expires_at") else None
    problems = []
    if cfg and not demo:
        if not social.reachable():
            problems.append("Meta downloads your pictures from this server, so posts need a public https address (PUBLIC_API_URL).")
        if not cfg.get("instagram_id"):
            problems.append("No Instagram business account is linked to your Page, so only Facebook posts can be published.")
        if not cfg.get("ad_account_id") or not cfg.get("lead_form_id"):
            problems.append("Adverts need an ad account and a lead form ID.")
        if row and row.status == "error":
            problems.append(row.last_error)
    return {"demo": demo, "connected": demo or bool(cfg), "sign_in_available": available(), "page": cfg.get("page_name") or cfg.get("page_id", ""), "instagram": cfg.get("instagram_name") or cfg.get("instagram_id", ""),
            "ad_account": cfg.get("ad_account_name") or cfg.get("ad_account_id", ""), "lead_form_id": cfg.get("lead_form_id", ""), "expires_at": expires,
            "expires_soon": bool(expires and expires - utcnow() < EXPIRES_SOON), "problems": problems, "choosing": None if demo else choices(db)}


def signed_user(signed_request: str) -> str:
    """The person named in a request signed by Facebook."""
    s = get_settings()
    sig, _, body = signed_request.partition(".")

    def raw(x: str) -> bytes:
        return base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))

    try:
        good = bool(s.meta_app_secret) and hmac.compare_digest(raw(sig), hmac.new(s.meta_app_secret.encode(), body.encode(), hashlib.sha256).digest())
        user = str(json.loads(raw(body)).get("user_id", "")) if good else ""
    except (ValueError, AttributeError) as e:
        raise Forbidden("Invalid signature") from e
    if not user:
        raise Forbidden("Invalid signature")
    return user


def forget(meta_user_id: str) -> int:
    """Facebook says this person removed the app or asked for their data to be deleted. We hold their token and id."""
    with system_session() as db:
        rows = list(db.scalars(select(Integration).where(Integration.provider == "meta_ads", Integration.config["meta_user_id"].astext == meta_user_id)))
        for r in rows:
            db.delete(r)
    return len(rows)
