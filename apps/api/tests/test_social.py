"""Facebook and Instagram: planning, publishing once, spending limits, sign-in and what each role may do."""
import base64
import hashlib
import hmac
import io
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from conftest import connect
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from growthos.adapters import meta, simulated
from growthos.adapters.types import PostSpec, Published
from growthos.config import get_settings
from growthos.core.db import utcnow
from growthos.core.errors import Conflict, DomainError, Invalid, ProviderError
from growthos.core.security import content_hash, decrypt_json
from growthos.main import app
from growthos.models import (
    Ad,
    AdChange,
    AdMetricDaily,
    AdSet,
    Approval,
    BudgetEntry,
    Campaign,
    Integration,
    Lead,
    MediaAsset,
    SocialPost,
)
from growthos.services import autopilot, creative, meta_ads, meta_policy, social, social_report
from growthos.services import campaigns as camp
from growthos.services.common import get_org

WEB = {"X-Requested-With": "growthos"}
COPY = {"primary_text": "We visit, look at your roof and give you a written quote. Ask us anything first.", "headline": "Rooftop solar near you",
        "variants": [{"primary_text": "Ask every provider the same three questions and compare the answers.", "headline": "Three questions to ask"}],
        "audiences": [{"name": "South", "areas": ["Velachery"]}, {"name": "West", "areas": ["Porur"]}]}


def plan(t, posts=3, reels=1, launch=True):
    with t.session() as db:
        c = social.plan_with_ai(db, theme="Help people choose well", count=posts, per_week=7, reels=reels, platforms=["facebook", "instagram"])
        a = camp.request_approval(db, c)
        if launch:
            camp.decide(db, a.id, True, user_id=t.user_id, actor="Owner")
            camp.execute_approval(db, a.id)
        return c.id


def make_due(t, cid):
    """Bring one post's time forward the way the clock would, keeping its approval honest."""
    with t.session() as db:
        p = social.posts_of(db, cid)[0]
        p.scheduled_at = social.now(db) - timedelta(minutes=1)
        db.flush()
        p.approved_hash = content_hash(social.payload(db, p))
        return p.id


def ads(t, budget=6000, days=10):
    with t.session() as db:
        c = camp.create_campaign(db, name="Meta", channel="meta_ads", segment="b2c", content=COPY, budget_total=Decimal(budget), days=days)
        c.content = {**c.content}
        db.flush()
        from growthos.models import BusinessProfile

        assert db.scalar(select(BusinessProfile.website))
        a = camp.request_approval(db, c)
        camp.decide(db, a.id, True, user_id=t.user_id, actor="Owner")
        assert camp.execute_approval(db, a.id).status == "executed"
        return c.id


def allow(t, **kw):
    with t.session() as db:
        autopilot.save_policy(db, autopilot.Policy(enabled=True, **kw), user_id=t.user_id, actor="Owner")


def results(t, cid, table):
    """table: {(audience, advert): (views, clicks, spend, leads)}"""
    with t.session() as db:
        today = social.now(db).date()
        c = db.get_one(Campaign, cid)
        c.started_at = social.now(db) - timedelta(days=4)
        for (s, a), (views, clicks, spend, leads) in table.items():
            ad = db.scalar(select(Ad).join(AdSet, AdSet.id == Ad.ad_set_id).where(AdSet.campaign_id == cid, AdSet.position == s, Ad.position == a))
            db.add(AdMetricDaily(org_id=t.id, ad_id=ad.id, day=today, impressions=views, clicks=clicks, spend=Decimal(spend)))
            for i in range(leads):
                db.add(Lead(org_id=t.id, type="b2c", name=f"L{s}{a}{i}", campaign_id=cid, ad_id=ad.id, source="meta_lead_form"))


# ---------------------------------------------------------------- organic posts


def test_nothing_is_published_before_approval_then_everything_on_time(org):
    cid = plan(org, launch=False)
    with org.session() as db:
        for p in social.posts_of(db, cid):
            p.scheduled_at = social.now(db) - timedelta(minutes=5)
        db.flush()
        assert social.due_ids(db) == []
    cid = plan(org)
    pid = make_due(org, cid)
    with org.session() as db:
        assert social.due_ids(db) == [pid]
        assert social.publish(db, pid) == "published" and social.publish(db, pid) == "not_due"
        p = db.get_one(SocialPost, pid)
        assert p.simulated and p.provider_ref.startswith("sim-")
        assert {x.status for x in social.posts_of(db, cid) if x.id != pid} == {"scheduled"}


def test_a_post_changed_behind_the_approval_is_refused(org):
    pid = make_due(org, plan(org))
    with org.session() as db:
        db.get_one(SocialPost, pid).caption = "Something nobody agreed to"
    with org.session() as db:
        assert social.publish(db, pid) == "failed" and "changed after it was approved" in db.get_one(SocialPost, pid).error


def test_pausing_everything_holds_posts_back(org):
    pid = make_due(org, plan(org))
    with org.session() as db:
        get_org(db).automation_paused = True
    with org.session() as db:
        assert social.due_ids(db) == [] and social.publish(db, pid) == "not_due"


@pytest.mark.parametrize(("found", "state", "ends"), [(Published("p1", "https://x"), "published", "published"), (None, "working", "failed")])
def test_a_lost_answer_never_posts_twice(org, monkeypatch, found, state, ends):
    pid, calls = make_due(org, plan(org)), []

    def publish(self, spec, container):
        calls.append(1)
        raise ProviderError("No answer", outcome_unknown=True)

    monkeypatch.setattr(simulated.SimMetaSocial, "publish", publish)
    monkeypatch.setattr(simulated.SimMetaSocial, "find", lambda *a: found)
    with org.session() as db:
        assert social.publish(db, pid) == "publishing"
    monkeypatch.setattr(simulated.SimMetaSocial, "state", lambda *a: state)
    for _ in range(6):
        with org.session() as db:
            p = db.get_one(SocialPost, pid)
            if p.status != "publishing":
                break
            p.next_check_at = social.now(db) - timedelta(seconds=1)
            db.commit()
            social.publish(db, pid)
    with org.session() as db:
        assert db.get_one(SocialPost, pid).status == ends and len(calls) == 1


def test_only_an_approver_can_change_an_approved_post(org, client_for):
    cid = plan(org)
    owner, marketer = client_for(org), client_for(org, "marketer")
    post = owner.get("/api/social/posts").json()[0]
    change = {"caption": "A clearer version of the same post, with the same offer of a visit."}
    assert marketer.patch(f"/api/social/posts/{post['id']}", json=change).status_code == 409
    assert owner.patch(f"/api/social/posts/{post['id']}", json=change).json()["status"] == "scheduled"
    assert owner.patch(f"/api/social/posts/{post['id']}", json={"caption": "Do you have diabetes? We can help you today."}).status_code == 422
    assert owner.delete(f"/api/social/posts/{post['id']}").json() == {"ok": True}
    with org.session() as db:
        assert db.scalar(select(func.count()).select_from(SocialPost).where(SocialPost.campaign_id == cid, SocialPost.status == "cancelled")) == 1


def test_making_a_plan_through_the_api_asks_first(org, client_for):
    c = client_for(org)
    made = c.post("/api/social/plans", json={"theme": "Answer common questions", "posts": 3, "reels": 0}).json()
    waiting = c.get("/api/approvals").json()
    assert [a["id"] for a in waiting] == [made["approval_id"]] and len(waiting[0]["payload"]["posts"]) == 6
    media = c.get(f"/api/social/media/{waiting[0]['payload']['posts'][0]['media_id']}")
    assert media.headers["content-type"] == "image/jpeg" and Image.open(io.BytesIO(media.content)).size == (1080, 1350)
    assert client_for(org, "viewer").post("/api/social/plans", json={"theme": "Answer common questions"}).status_code == 403


# ---------------------------------------------------------------- pictures


def test_media_links(make_org, client_for, anon):
    a, b = make_org(), make_org()
    with a.session() as db:
        m = creative.reel(db, [creative.Scene(headline="One"), creative.Scene(headline="Two")])
        photo = creative.upload(db, "photo", _picture(), "Site.jpg")
        link, private, mid = social.public_media_url(m), social.public_media_url(photo), m.id
    path = link.split("/api")[1]
    part = anon.get(f"/api{path}", headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and len(part.content) == 10 and part.headers["content-range"] == "bytes 0-9/1000"
    assert anon.get(f"/api{path[:-1]}x").status_code == 403
    assert anon.get(f"/api{private.split('/api')[1]}").status_code == 404
    assert client_for(b).get(f"/api/social/media/{mid}").status_code == 404
    assert anon.get(f"/api/social/media/{mid}").status_code == 401


def _picture(size=(900, 900), **kw):
    buf = io.BytesIO()
    img = Image.new("RGB", size, "#88aacc")
    exif = img.getexif()
    exif[0x010E] = "secret location"
    img.save(buf, "JPEG", exif=exif, **kw)
    return buf.getvalue()


def test_uploads_lose_hidden_data_and_bad_files_are_refused(org, client_for):
    c = client_for(org)
    assert b"secret location" in _picture()
    up = c.post("/api/social/media?kind=photo&name=Roof%20in%20Porur", files={"file": ("a.jpg", _picture(), "image/jpeg")}).json()
    raw = c.get(f"/api/social/media/{up['id']}").content
    assert up["name"] == "Roof in Porur" and b"secret location" not in raw
    assert c.post("/api/social/media", files={"file": ("a.jpg", b"<svg onload=alert(1)>", "image/jpeg")}).status_code == 422
    assert c.post("/api/social/media", files={"file": ("a.jpg", _picture((200, 200)), "image/jpeg")}).status_code == 422
    assert c.delete(f"/api/social/media/{up['id']}").json() == {"ok": True}


def test_a_reel_is_a_real_video(org, real_video):
    with org.session() as db:
        m = creative.reel(db, [creative.Scene(headline="Ask first"), creative.Scene(headline="Then decide")])
        assert m.data[4:8] == b"ftyp" and m.seconds >= 3 and (m.width, m.height) == (1080, 1920)


def test_policy_checks():
    assert meta_policy.problems("Are you diabetic? Buy now") and meta_policy.problems("Guaranteed savings of 100%")
    assert meta_policy.post_problems("Like and share to win a prize today", [], {})
    assert not meta_policy.ad_problems(COPY)


# ---------------------------------------------------------------- adverts and spending limits


def test_audiences_share_the_approved_total(org):
    cid = ads(org, 6001)
    with org.session() as db:
        sets = list(db.scalars(select(AdSet).where(AdSet.campaign_id == cid)))
        assert len(sets) == 2 and sum(s.budget for s in sets) == Decimal(6001) and all(s.provider_ref for s in sets)
        assert db.scalar(select(func.count()).select_from(Ad).where(Ad.campaign_id == cid, Ad.provider_ref.is_not(None))) == 4
        with pytest.raises(Invalid):  # too little money to compare two audiences
            camp.create_campaign(db, name="Tiny", channel="meta_ads", segment="b2c", content=COPY, budget_total=Decimal(1000), days=10)


def test_tuning_needs_a_permission_that_matches_its_approval(org):
    cid = ads(org)
    results(org, cid, {(0, 0): (8000, 160, 900, 6), (0, 1): (8000, 40, 700, 0), (1, 0): (4000, 80, 500, 1), (1, 1): (100, 1, 10, 0)})
    with org.session() as db:
        assert autopilot.tune_all(db) == 0
    allow(org)
    with org.session() as db:  # someone edits the settings directly
        o = get_org(db)
        o.settings = {**o.settings, "autopilot": {**o.settings["autopilot"], "scale": True, "scale_limit": "50000", "target_cpl": "5000"}}
    with org.session() as db:
        assert autopilot.permission(db) is None and autopilot.tune_all(db) == 0
    allow(org)
    with org.session() as db:
        assert autopilot.tune_all(db) >= 1
        assert db.scalar(select(Ad.status).join(AdSet, AdSet.id == Ad.ad_set_id).where(AdSet.campaign_id == cid, AdSet.position == 0, Ad.position == 1)) == "paused"
        assert db.scalar(select(AdChange).where(AdChange.kind == "pause_ad")).evidence
        assert autopilot.tune_all(db) == 0  # once a day


def test_moving_budget_keeps_the_total(org):
    cid = ads(org, 6000)
    allow(org, pause_ads=False)
    results(org, cid, {(0, 0): (8000, 200, 900, 12), (1, 0): (8000, 200, 1000, 0)})
    with org.session() as db:
        assert autopilot.tune_all(db) == 1
        a, b = db.scalars(select(AdSet).where(AdSet.campaign_id == cid).order_by(AdSet.position))
        assert a.budget > 3000 > b.budget >= Decimal(1100) and a.budget + b.budget <= 6000 and b.status == "paused"


@pytest.mark.parametrize(("limit", "budget", "added"), [(5000, 20000, 1200), (700, 20000, 700), (5000, 6500, 500), (150, 20000, 0)])
def test_scaling_stays_inside_every_limit(make_org, limit, budget, added):
    t = make_org(budget=budget)
    cid = ads(t, 6000)
    allow(t, pause_ads=False, shift_budget=False, scale=True, scale_limit=Decimal(limit), target_cpl=Decimal(200))
    results(t, cid, {(0, 0): (20000, 400, 1500, 20), (1, 0): (20000, 400, 1500, 20)})
    with t.session() as db:
        autopilot.tune_all(db)
        c = db.get_one(Campaign, cid)
        assert c.budget_total == 6000 + added and autopilot.scaled_this_month(db) == added and camp.committed(db) == c.budget_total <= budget
        assert db.scalar(select(func.sum(AdSet.budget)).where(AdSet.campaign_id == cid)) <= c.budget_total


@pytest.mark.parametrize(("unknown", "total"), [(False, 6000), (True, 7200)])
def test_a_refused_raise_is_given_back_and_an_unclear_one_counts_as_spent(org, monkeypatch, unknown, total):
    cid = ads(org, 6000)
    allow(org, pause_ads=False, shift_budget=False, scale=True, scale_limit=Decimal(5000), target_cpl=Decimal(200))
    results(org, cid, {(0, 0): (20000, 400, 1500, 20), (1, 0): (20000, 400, 1500, 20)})

    def no(self, ref, amount):
        raise ProviderError("No", outcome_unknown=unknown, http_status=0 if unknown else 400)

    monkeypatch.setattr(simulated.SimMetaAds, "set_ad_set_budget", no)
    with org.session() as db:
        autopilot.tune_all(db)
        assert camp.committed(db) == total == db.get_one(Campaign, cid).budget_total


def test_a_half_built_campaign_is_stopped(org, monkeypatch):
    stopped = []

    def launch(self, spec):
        spec.refs["campaign"] = "c1"
        raise ProviderError("Advert refused", http_status=400)

    monkeypatch.setattr(simulated.SimMetaAds, "launch", launch)
    monkeypatch.setattr(simulated.SimMetaAds, "set_active", lambda self, ref, on: stopped.append((ref, on)))
    with org.session() as db:
        c = camp.create_campaign(db, name="Meta", channel="meta_ads", segment="b2c", content=COPY, budget_total=Decimal(5000), days=10)
        a = camp.request_approval(db, c)
        camp.decide(db, a.id, True, user_id=org.user_id, actor="Owner")
        assert camp.execute_approval(db, a.id).status == "failed"
        assert stopped == [("c1", False)] and camp.committed(db) == 0


def test_autopilot_fills_the_calendar_and_asks_unless_told_otherwise(make_org):
    ask, auto = make_org(), make_org()
    allow(ask, posts_per_week=3)
    allow(auto, posts_per_week=3, publish="auto")
    with ask.session() as db:
        assert autopilot.fill_calendar(db) is None
        assert db.scalar(select(Approval.status).where(Approval.kind == "launch_campaign")) == "pending"
        assert autopilot.fill_calendar(db) is None and db.scalar(select(func.count()).select_from(Campaign)) == 1
    with auto.session() as db:
        a = autopilot.fill_calendar(db)
        assert a.status == "approved" and a.decided_by is None and "standing permission" in a.decision_note
        assert camp.execute_approval(db, a.id).status == "executed" and social.upcoming(db) >= 2
        assert db.scalar(select(func.count()).select_from(BudgetEntry)) == 0


@pytest.mark.parametrize("per_week", [1, 4, 7, 10, 14])
def test_no_seven_days_hold_more_posts_than_allowed(org, per_week):
    """Plans made one after another share the owner's weekly number, whatever is already on the calendar."""
    with org.session() as db:
        for n in (3, 4, 5):
            social.create_plan(db, name="Plan", theme="t", per_week=per_week, posts=social.write_plan(db, social.get_llm("demo"), theme="t", count=n, reels=0, platforms=["facebook", "instagram"])[0].posts)
        days = sorted(p.astimezone(social._zone(db)).date() for p in db.scalars(select(SocialPost.scheduled_at).distinct()))
        assert len(days) == 12
        assert max(sum(1 for x in days if 0 <= (x - d).days < 7) for d in days) == min(per_week, 12)


def test_a_post_delayed_by_a_pause_keeps_the_agreed_pace(org):
    with org.session() as db:
        c = social.plan_with_ai(db, theme="Help people choose well", count=4, per_week=2, reels=0, platforms=["facebook", "instagram"])
        a = camp.request_approval(db, c)
        camp.decide(db, a.id, True, user_id=org.user_id, actor="Owner")
        camp.execute_approval(db, a.id)
        first = db.scalar(select(func.min(SocialPost.scheduled_at)))
        pair = list(db.scalars(select(SocialPost).where(SocialPost.scheduled_at == first)))
        late = social.now(db) - timedelta(hours=9)
        for p in pair:
            p.scheduled_at, p.simulated = late, False
        db.flush()
        for p in pair:
            p.approved_hash = content_hash(social.payload(db, p))
        db.commit()
        assert social.publish(db, pair[0].id) == "moved" and social.publish(db, pair[1].id) == "not_due"
        assert pair[0].scheduled_at == pair[1].scheduled_at > social.now(db)
        assert all(p.approved_hash == content_hash(social.payload(db, p)) for p in pair)
        days = sorted(p.date() for p in db.scalars(select(SocialPost.scheduled_at).distinct()))
        assert len(days) == 4 and max(sum(1 for x in days if 0 <= (x - d).days < 7) for d in days) == 2


def test_ideas_rest_before_they_come_back(org):
    with org.session() as db:
        for _ in range(3):
            social.plan_with_ai(db, theme="Help people choose well", count=3, per_week=4, reels=0, platforms=["instagram"])
        captions = list(db.scalars(select(SocialPost.caption)))
        assert len(set(captions)) == len(captions) == 9


def test_only_approvers_set_the_permission(org, client_for):
    terms = {"enabled": True, "scale": True, "scale_limit": 3000, "target_cpl": 500}
    assert client_for(org, "marketer").put("/api/social/autopilot", json=terms).status_code == 403
    owner = client_for(org)
    assert owner.put("/api/social/autopilot", json={"enabled": True, "scale": True}).status_code == 422
    assert owner.put("/api/social/autopilot", json={**terms, "scale_limit": 10**6}).status_code == 422
    assert owner.put("/api/social/autopilot", json=terms).status_code == 200
    seen = owner.get("/api/social").json()
    assert seen["in_force"] and seen["policy"]["scale_step"] == 20 and seen["connection"]["connected"]


def test_results_join_paid_and_free(org):
    cid = ads(org)
    results(org, cid, {(0, 0): (1000, 50, 800, 4)})
    with org.session() as db:
        lead = db.scalar(select(Lead).where(Lead.campaign_id == cid).limit(1))
        lead.stage, lead.deal_value = "won", Decimal(8000)
        camp.store_metrics(db, db.get_one(Campaign, cid), [simulated.AdMetrics(social.now(db).date(), 1000, 50, 800, 700, 60)])
        r = social_report.results(db, 30)
        assert r["totals"]["leads"] == 4 and r["totals"]["cost_per_lead"] == 200 and r["totals"]["acquisition_cost"] == 800 and r["totals"]["roi"] == 9 and r["totals"]["reach"] == 700
        assert r["campaigns"][0]["audiences"][0]["ads"][0]["leads"] == 4


# ---------------------------------------------------------------- the real connection


GRAPH = "https://graph.facebook.com/v27.0"
PAGE = {"id": "77", "name": "Power World", "access_token": "PAGE-TOKEN", "tasks": [], "instagram_business_account": {"id": "88", "username": "powerworld"}}


@pytest.fixture
def meta_app(monkeypatch):
    monkeypatch.setattr(get_settings(), "meta_app_id", "123")


def signed_in(t, client_for):
    """A browser, so cookies behave as they do for a real owner."""
    b = TestClient(app, headers=WEB, base_url="http://localhost:3100", follow_redirects=False)
    b.cookies.set("gos_session", client_for(t).headers["Authorization"][7:])
    b.cookies.set("gos_org", str(t.id))
    return b


def fake_facebook():
    respx.post(f"{GRAPH}/oauth/access_token").mock(side_effect=[httpx.Response(200, json={"access_token": "SHORT"}), httpx.Response(200, json={"access_token": "LONG-TOKEN", "expires_in": 5184000})])
    respx.get(f"{GRAPH}/me").respond(json={"id": "555"})
    respx.get(f"{GRAPH}/me/permissions").respond(json={"data": [{"permission": p, "status": "granted"} for p in meta.SCOPES]})
    respx.get(f"{GRAPH}/me/accounts").respond(json={"data": [PAGE]})
    respx.get(f"{GRAPH}/me/adaccounts").respond(json={"data": [{"account_id": "999", "name": "Main", "currency": "INR"}]})


@respx.mock
def test_connecting_with_facebook(make_org, client_for, meta_app):
    t = make_org(mode="live")
    b = signed_in(t, client_for)
    fake_facebook()
    url = b.post("/api/social/connect").json()["url"]
    q = parse_qs(urlsplit(url).query)
    assert url.startswith("https://www.facebook.com/") and q["redirect_uri"] == ["http://localhost:3100/api/social/connect/callback"]
    stranger = signed_in(t, client_for)  # the same link in another browser
    assert stranger.get("/api/social/connect/callback", params={"state": q["state"][0], "code": "C"}).headers["location"].endswith("connect=expired")
    back = b.get("/api/social/connect/callback", params={"state": q["state"][0], "code": "C"})
    assert back.headers["location"] == "http://localhost:3100/social?connect=choose"
    shown = b.get("/api/social")
    assert shown.json()["connection"]["choosing"]["pages"][0]["name"] == "Power World" and "TOKEN" not in shown.text
    subscribed = respx.post(f"{GRAPH}/77/subscribed_apps").respond(json={"success": True})
    assert b.put("/api/social/connect", json={"page_id": "1"}).status_code == 422
    assert b.put("/api/social/connect", json={"page_id": "77", "ad_account_id": "act_1"}).status_code == 422
    assert b.put("/api/social/connect", json={"page_id": "77", "ad_account_id": "act_999", "lead_form_id": "44"}).json() == {"todo": []}
    sent = subscribed.calls[0].request
    assert "PAGE-TOKEN" not in str(sent.url) and sent.headers["authorization"] == "Bearer PAGE-TOKEN" and "appsecret_proof=" in str(sent.url)
    with t.session() as db:
        row = db.scalar(select(Integration))
        assert row.provider == "meta_ads" and decrypt_json(row.credentials)["access_token"] == "LONG-TOKEN" and b"LONG-TOKEN" not in bytes(row.credentials) and "access_token" not in row.config
    everything = b.get("/api/integrations").text + b.get("/api/social").text
    assert "TOKEN" not in everything and "555" not in everything
    gone = respx.delete(f"{GRAPH}/555/permissions").respond(json={"success": True})
    assert b.delete("/api/integrations/meta_ads").json() == {"ok": True} and gone.called
    assert not b.get("/api/social").json()["connection"]["connected"]


def test_sign_in_belongs_to_the_person_and_browser_that_started_it(make_org, client_for, meta_app):
    t, other = make_org(mode="live"), make_org(mode="live")
    b = signed_in(t, client_for)
    state = parse_qs(urlsplit(b.post("/api/social/connect").json()["url"]).query)["state"][0]
    assert b.get("/api/social/connect/callback", params={"state": state, "error": "access_denied"}).headers["location"].endswith("connect=cancelled")
    b.post("/api/social/connect")
    b.cookies.set("gos_session", client_for(other).headers["Authorization"][7:])
    assert b.get("/api/social/connect/callback", params={"state": state, "code": "C"}).headers["location"].endswith("connect=expired")
    assert client_for(t, "marketer").post("/api/social/connect").status_code == 403


def test_demo_businesses_cannot_connect(org, client_for, meta_app):
    assert client_for(org).post("/api/social/connect").status_code == 422


def test_facebook_can_ask_us_to_forget_someone(make_org, anon):
    t, who = make_org(mode="live"), uuid.uuid4().hex
    connect(t, "meta_ads", access_token="x", page_id="1", meta_user_id=who)

    def signed(secret):
        body = base64.urlsafe_b64encode(json.dumps({"user_id": who, "algorithm": "HMAC-SHA256"}).encode()).decode().rstrip("=")
        return base64.urlsafe_b64encode(hmac.new(secret, body.encode(), hashlib.sha256).digest()).decode().rstrip("=") + "." + body

    assert anon.post("/api/webhooks/meta/delete-data", data={"signed_request": signed(b"wrong")}).status_code == 403
    with t.session() as db:
        assert db.scalar(select(Integration))
    assert anon.post("/api/webhooks/meta/delete-data", data={"signed_request": signed(b"meta-secret")}).json()["confirmation_code"]
    with t.session() as db:
        assert db.scalar(select(Integration)) is None


def test_live_posts_need_a_connection_and_a_public_address(make_org, monkeypatch):
    t = make_org(mode="live")
    with t.session() as db:
        with pytest.raises(DomainError, match="Connect your Facebook Page"):
            social.require_connection(db, {"facebook"})
    connect(t, "meta_ads", access_token="x", page_id="1")
    with t.session() as db:
        with pytest.raises(DomainError, match="Instagram"):
            social.require_connection(db, {"instagram"})
        with pytest.raises(Invalid, match="public https"):
            social.require_connection(db, {"facebook"})
        monkeypatch.setattr(get_settings(), "public_api_url", "https://grow.example.com/api")
        social.require_connection(db, {"facebook"})
        with pytest.raises(DomainError, match="lead form"):
            meta_ads.require_account(db)


@respx.mock
def test_publishing_calls():
    api = meta.MetaSocial({"access_token": "USER", "page_id": "77", "instagram_id": "88", "page_access_token": "PAGE"})
    made = respx.post(f"{GRAPH}/88/media").respond(json={"id": "c1"})
    respx.get(f"{GRAPH}/c1").respond(json={"status_code": "FINISHED"})
    respx.post(f"{GRAPH}/88/media_publish").respond(json={"id": "m1"})
    respx.get(f"{GRAPH}/m1").respond(json={"permalink": "https://www.instagram.com/p/x"})
    spec = PostSpec("instagram", "image", "Hello", "https://x.example.com/a.jpg", "Alt")
    ref = api.create(spec)
    assert api.state(spec, ref) == "ready" and api.publish(spec, ref) == Published("m1", "https://www.instagram.com/p/x")
    assert json.loads(made.calls[0].request.content)["image_url"].endswith("a.jpg") and made.calls[0].request.headers["authorization"] == "Bearer PAGE"
    photo = respx.post(f"{GRAPH}/77/photos").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderError) as e:
        api.publish(PostSpec("facebook", "image", "Hello", "https://x.example.com/a.jpg", "Alt"), "")
    assert e.value.details["outcome_unknown"] and photo.call_count == 1


def test_a_failed_post_can_be_fixed_and_a_published_one_cannot(org):
    pid = make_due(org, plan(org))
    with org.session() as db:
        social.publish(db, pid)
        with pytest.raises(Conflict):
            social.edit_post(db, db.get_one(SocialPost, pid), {}, may_approve=True, actor="Owner")
        p = db.scalar(select(SocialPost).where(SocialPost.status == "scheduled").limit(1))
        p.status, p.error = "failed", "No"
        social.edit_post(db, p, {"scheduled_at": utcnow() + timedelta(days=2)}, may_approve=True, actor="Owner")
        assert p.status == "scheduled" and not p.error and p.approved_hash == content_hash(social.payload(db, p))
        assert db.get_one(MediaAsset, p.media_id)
