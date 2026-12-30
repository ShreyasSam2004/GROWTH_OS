import json
import time

import pytest
from conftest import connect
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from growthos.core.errors import UnsafeUrl
from growthos.core.http import check_url
from growthos.core.security import sign_payload
from growthos.models import Conversation, Integration, Lead, Message, WebhookEvent
from growthos.services import campaigns as camp


def publish(org, **content):
    with org.session() as db:
        p = camp.create_page(db, title="Solar", content={"headline": "Rooftop solar in Chennai", "show_estimator": True, **content})
        a = camp.request_approval(db, p)
        slug = p.slug
        camp.decide(db, a.id, True, user_id=org.user_id, actor="o")
        camp.execute_approval(db, a.id)
        return slug


def test_only_published_pages_are_public(org, anon):
    with org.session() as db:
        slug = camp.create_page(db, title="Draft", content={"headline": "Not ready"}).slug
    assert anon.get(f"/api/public/pages/{org.slug}/{slug}").status_code == 404
    live = anon.get(f"/api/public/pages/{org.slug}/{publish(org)}").json()
    assert live["org"]["demo"] and live["estimator"]["fields"][0]["key"] == "monthly_bill" and "id" not in live["org"]


def test_form_needs_consent_and_a_way_to_reply(org, anon):
    good = {"org": org.slug, "name": "Asha", "phone": "9840012345", "consent": True, "message": "Need solar", "attributes": {"monthly_bill": 5000}}
    assert anon.post("/api/public/leads", json={**good, "consent": False}).status_code == 403
    assert anon.post("/api/public/leads", json={**good, "phone": "12"}).status_code == 422
    assert anon.post("/api/public/leads", json={**good, "company_url": "http://spam"}).json() == {"ok": True}
    with org.session() as db:
        assert db.scalar(select(func.count()).select_from(Lead)) == 0
    assert anon.post("/api/public/leads", json=good).status_code == 200
    with org.session() as db:
        assert db.scalar(select(Lead)).intent == "stated"


def test_estimate_endpoint_shows_assumptions(org, anon):
    r = anon.post("/api/public/estimate", json={"org": org.slug, "inputs": {"monthly_bill": 5000, "property_type": "home"}}).json()
    assert r["assumptions"] and r["disclaimer"] and r["missing"]
    assert anon.post("/api/public/estimate", json={"org": org.slug, "inputs": {"monthly_bill": -5}}).status_code == 422


def test_widget_conversation_and_token(org, anon):
    s = anon.post("/api/public/chat", json={"key": org.widget_key}).json()
    h = {"X-Chat-Token": s["token"]}
    r = anon.post("/api/public/chat/message", json={"text": "Hello", "id": "abcdefgh"}, headers=h).json()
    assert [m["sender"] for m in r["messages"]] == ["customer", "ai"]
    again = anon.post("/api/public/chat/message", json={"text": "Hello", "id": "abcdefgh"}, headers=h).json()
    assert len(again["messages"]) == 2
    assert anon.get("/api/public/chat/messages", headers={"X-Chat-Token": s["token"][:-2] + "zz"}).status_code == 403


def test_referral_attributes_the_new_customer(org, client_for, anon):
    c = client_for(org)
    content = {"headline": "Refer a friend", "message": "Share your link", "referrer_reward": "Reward", "friend_reward": "", "terms": "Terms"}
    cid = c.post("/api/campaigns", json={"name": "Referral", "channel": "referral", "content": content}).json()["id"]
    c.post(f"/api/approvals/{c.post(f'/api/campaigns/{cid}/submit').json()['id']}/decision", json={"approve": True})
    code = c.post(f"/api/campaigns/{cid}/referral-links", json={}).json()["code"]
    assert anon.get(f"/api/public/referral/{code}").status_code == 200
    anon.post("/api/public/leads", json={"org": org.slug, "name": "Friend", "phone": "9840011111", "consent": True, "referral": code})
    with org.session() as db:
        lead = db.scalar(select(Lead))
        assert lead.source == "referral" and str(lead.campaign_id) == cid


# ------------------------------------------------------------ webhooks


def wa(number="555", mid="wamid.A", text="Hello"):
    return json.dumps({"entry": [{"id": "1", "changes": [{"field": "messages", "value": {"metadata": {"phone_number_id": number}, "contacts": [{"wa_id": "919840012345", "profile": {"name": "Asha"}}],
                                                                                          "messages": [{"id": mid, "from": "919840012345", "text": {"body": text}}]}}]}]}).encode()


def signed(raw):
    return {"X-Hub-Signature-256": "sha256=" + sign_payload("meta-secret", raw), "Content-Type": "application/json"}


def test_meta_verification(anon):
    q = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"}
    assert anon.get("/api/webhooks/meta", params=q).text == "42"
    assert anon.get("/api/webhooks/meta", params={**q, "hub.verify_token": "no"}).status_code == 403


def test_whatsapp_webhook_is_verified_routed_and_deduplicated(make_org, anon):
    t, other = make_org(mode="live"), make_org(mode="live")
    number = t.slug
    connect(t, "whatsapp", access_token="x", phone_number_id=number)
    connect(other, "whatsapp", access_token="y", phone_number_id=other.slug)
    raw = wa(number)
    assert anon.post("/api/webhooks/meta", content=raw).status_code == 403
    assert anon.post("/api/webhooks/meta", content=raw + b" ", headers=signed(raw)).status_code == 403
    assert anon.post("/api/webhooks/meta", content=raw, headers=signed(raw)).json() == {"accepted": 1}
    assert anon.post("/api/webhooks/meta", content=raw, headers=signed(raw)).json() == {"accepted": 0}
    assert anon.post("/api/webhooks/meta", content=wa("unknown"), headers=signed(wa("unknown"))).json() == {"accepted": 0}
    with t.session() as db:
        assert db.scalar(select(func.count()).select_from(Message).where(Message.direction == "in")) == 1
        assert db.scalar(select(Conversation)).channel == "whatsapp" and db.scalar(select(WebhookEvent)).status == "processed"
    with other.session() as db:
        assert db.scalar(select(func.count()).select_from(Message)) == 0


def test_failed_webhook_is_kept_and_recovered(make_org, anon, monkeypatch):
    from datetime import timedelta

    from growthos.adapters import meta
    from growthos.core.db import utcnow
    from growthos.core.errors import ProviderError
    from growthos.worker import jobs

    t = make_org(mode="live")
    connect(t, "meta_ads", access_token="x", page_id=t.slug, ad_account_id="1", lead_form_id="2")
    raw = json.dumps({"entry": [{"id": t.slug, "changes": [{"field": "leadgen", "value": {"leadgen_id": "L1", "page_id": t.slug}}]}]}).encode()

    def down(self, _):
        raise ProviderError("Meta is down", retryable=True)

    monkeypatch.setattr(meta.MetaAds, "lead", down)
    assert anon.post("/api/webhooks/meta", content=raw, headers=signed(raw)).json() == {"accepted": 1}
    with t.session() as db:
        e = db.scalar(select(WebhookEvent))
        assert e.status == "failed" and e.attempts == 1 and "Meta is down" in e.error
        e.created_at = utcnow() - timedelta(minutes=5)
    monkeypatch.setattr(meta.MetaAds, "lead", lambda self, i: {"fields": {"full_name": "Asha", "phone_number": "+919840012345"}, "campaign_id": None, "id": i})
    jobs.recover(t.id)
    with t.session() as db:
        assert db.scalar(select(WebhookEvent)).status == "processed" and db.scalar(select(Lead)).name == "Asha"


def test_email_webhook_rejects_bad_and_old_signatures(org, anon):
    raw = json.dumps({"id": "e1", "in_reply_to": ["<x>"], "sender": "a@b.example.com", "text": "hi"}).encode()

    def post(ts, secret="email-secret"):
        return anon.post(f"/api/webhooks/email/{org.slug}", content=raw, headers={"X-Timestamp": str(ts), "X-Signature": sign_payload(secret, str(ts).encode() + b"." + raw)})

    now = int(time.time())
    assert post(now).json() == {"outcome": "unmatched"}
    assert post(now, "wrong").status_code == 403
    assert post(now - 3600).status_code == 403


# ------------------------------------------------------------ security


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest/meta-data", "http://10.0.0.5/", "http://[::1]/", "file:///etc/passwd", "http://example.com:22/",
                                 "http://user:pw@example.com/", "http://0.0.0.0/", "http://[::ffff:127.0.0.1]/", "http://2130706433/"])
def test_internal_addresses_cannot_be_fetched(url):
    with pytest.raises(UnsafeUrl):
        check_url(url)


def test_redirect_to_internal_address_is_blocked(monkeypatch):
    import httpx

    from growthos.core import http

    real_get = http._pinned_get
    monkeypatch.setattr(http, "_pinned_get", lambda u: httpx.Response(302, headers={"location": "http://127.0.0.1/admin"}) if "start" in u else real_get(u))
    with pytest.raises(UnsafeUrl):
        http.fetch_public("https://start.example.com/")


def test_cookie_requests_need_the_csrf_header(anon):
    email = f"new-{time.time_ns()}@example.com"
    assert anon.post("/api/auth/signup", json={"email": email, "password": "long-enough-1", "name": "New"}).status_code == 200
    assert "gos_session" in anon.cookies
    body = {"name": "My gym", "industry": "gym"}
    assert anon.post("/api/orgs", json=body).status_code == 403
    assert anon.post("/api/orgs", json=body, headers={"X-Requested-With": "growthos"}).status_code == 200
    assert anon.get("/api/auth/me").json()["org"]["onboarded"] is False


def test_login_does_not_reveal_which_part_was_wrong(anon):
    email = f"known-{time.time_ns()}@example.com"
    anon.post("/api/auth/signup", json={"email": email, "password": "long-enough-1", "name": "K"})
    anon.cookies.clear()
    a = anon.post("/api/auth/login", json={"email": email, "password": "wrong-password"})
    b = anon.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    assert a.status_code == b.status_code == 422 and a.json() == b.json()
    assert anon.get("/api/auth/me").status_code == 401
    assert anon.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code in (401, 403)


def test_changing_a_password_signs_out_other_devices(anon, monkeypatch):
    from growthos.main import app

    csrf = {"X-Requested-With": "growthos"}
    email = f"pw-{time.time_ns()}@example.com"
    anon.post("/api/auth/signup", json={"email": email, "password": "long-enough-1", "name": "K"})
    other = TestClient(app)
    other.cookies.update(dict(anon.cookies))
    assert anon.post("/api/auth/password", json={"current": "not-this-one", "new": "long-enough-2"}, headers=csrf).status_code == 422
    assert other.get("/api/auth/me").status_code == 200
    time.sleep(1.1)  # sessions are dated to the second
    assert anon.post("/api/auth/password", json={"current": "long-enough-1", "new": "long-enough-2"}, headers=csrf).status_code == 200
    assert anon.get("/api/auth/me").status_code == 200 and other.get("/api/auth/me").status_code == 401
    assert other.post("/api/auth/login", json={"email": email, "password": "long-enough-1"}).status_code == 422
    assert other.post("/api/auth/login", json={"email": email, "password": "long-enough-2"}).status_code == 200


def test_credentials_are_encrypted_and_never_returned(make_org, client_for):
    t = make_org(mode="live")
    c = client_for(t)
    assert c.put("/api/integrations/hunter", json={"api_key": "super-secret-key"}).status_code == 200
    with t.session() as db:
        row = db.scalar(select(Integration))
        assert b"super-secret-key" not in row.credentials and "super" not in json.dumps(row.config)
    listing = c.get("/api/integrations").text
    assert "super-secret-key" not in listing and '"has_credentials":true' in listing.replace(" ", "")
    assert "super-secret-key" not in c.get("/api/audit").text


def test_rate_limit(anon, monkeypatch):
    from growthos.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    codes = [anon.post("/api/auth/login", json={"email": "rl@example.com", "password": "wrong-password"}).status_code for _ in range(12)]
    assert 429 in codes
