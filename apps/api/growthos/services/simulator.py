"""Synthetic customers for demo organisations. Everything goes through the same services real traffic uses,
so the demo exercises real behaviour rather than canned screens."""
import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growthos.adapters.geo import neighbourhoods
from growthos.adapters.registry import org_mode
from growthos.adapters.simulated import PEOPLE, SimAds, SimGoogleAds, SimMetaAds, fake_phone, rng
from growthos.adapters.types import AdMetrics
from growthos.core.db import now, org_of
from growthos.core.errors import Forbidden
from growthos.industries.base import get_industry
from growthos.models import (
    Ad,
    AdMetricDaily,
    AdSet,
    Campaign,
    LandingPage,
    Lead,
    Message,
    SimEvent,
    SocialPost,
)
from growthos.services import campaigns as camp
from growthos.services import meta_ads
from growthos.services.common import get_org
from growthos.services.leads import capture_lead

REPLIES = (
    (24, "Thanks for writing. We have been looking into this. Can someone visit us next week?"),
    (12, "Interesting. Please send indicative pricing and a couple of references."),
    (8, "Not a priority for us this year, but please check back after the next budget."),
    (4, "Please remove me from your list."),
    (6, "__auto__I am out of office until Monday and will reply when I return."),
    (4, "__bounce__"),
    (42, ""),
)


def _guard(db: Session) -> None:
    if org_mode(db) != "demo":
        raise Forbidden("Simulated activity is only available in demo organisations")


def after_send(db: Session, msg: Message) -> None:
    """Queue a plausible response to a simulated email."""
    if msg.channel != "email" or org_mode(db) != "demo" or not msg.campaign_id or msg.sender == "human":
        return
    if db.scalar(select(Message.id).where(Message.lead_id == msg.lead_id, Message.direction == "in", Message.channel == "email").limit(1)):
        return  # one reply per business keeps threads realistic
    r = rng("reply", msg.to_address, msg.subject)
    text = r.choices([t for _, t in REPLIES], [w for w, _ in REPLIES])[0]
    if text:
        delay = timedelta(seconds=r.randrange(15, 90)) if r.random() < .5 else timedelta(hours=r.randrange(5, 40))
        db.add(SimEvent(org_id=org_of(db), kind="email_reply", payload={"message_id": str(msg.id), "text": text}, due_at=now(db) + delay))


def process_events(db: Session, limit: int = 50) -> int:
    from growthos.services.messaging import receive_email

    _guard(db)
    due = list(db.scalars(select(SimEvent).where(SimEvent.processed_at.is_(None), SimEvent.due_at <= now(db)).order_by(SimEvent.due_at)
                          .limit(limit).with_for_update(skip_locked=True)))
    for e in due:
        e.processed_at = now(db)
        msg = db.get(Message, uuid.UUID(e.payload["message_id"]))
        if msg and msg.provider_message_id:
            text = e.payload["text"]
            outcome = receive_email(db, refs=[msg.provider_message_id], from_addr=msg.to_address, external_id=f"sim-{e.id}", bounce=text == "__bounce__",
                                    auto=text.startswith("__auto__"), text=text.removeprefix("__auto__"))
            if outcome == "reply":
                draft_reply(db, msg)
    return len(due)


def draft_reply(db: Session, original: Message) -> None:
    from growthos.services.inbound import suggest_email_reply

    if original.conversation_id:
        suggest_email_reply(db, original.conversation_id)


def _persona(db: Session, seed: Any) -> dict[str, Any]:
    from growthos.services.profile import get_profile

    r = rng("persona", seed)
    city = str((get_profile(db).locations or ["Chennai"])[0])
    homes = [a for a in neighbourhoods(city) if a[3] == "residential"]
    # Demand is uneven on purpose so analytics have something to find.
    area = r.choices(homes, [6, 4, 5, 2, 2, 1, 1][:len(homes)] or None)[0]
    casual = r.random() < .42  # some enquiries are out of area, low need or only browsing
    bill = r.choice((700, 900, 1200)) if casual else r.choice((2400, 3200, 4100, 5200, 6800, 8500, 11000))
    place, town = ("Vellore", "Vellore") if casual and r.random() < .6 else (area[0], city)
    return {"name": f"{r.choice(PEOPLE).split()[0]} {r.choice('ABCDGHJKLMNPRSTV')}", "phone": fake_phone(r), "locality": place, "city": town, "bill": bill, "r": r,
            "timeline": "Just exploring" if casual else r.choice(("This month", "Within 3 months", "Within 3 months", ""))}


def _form_lead(db: Session, c: Campaign, story: str, ad: Ad | None = None) -> Lead:
    p = _persona(db, story)
    ind = get_industry(get_org(db).industry)
    attrs = {"monthly_bill": p["bill"], "property_type": "home"} if ind.estimator else {}
    e = rng("email", story)  # separate, so that adding it did not change the rest of the demo's story
    email = f"{p['name'].split()[0].lower()}.{e.randrange(1000, 9999)}@example.com" if e.random() < .7 else None
    need = f"{ind.segments[-1].label}: would like to know more" if not ind.estimator else f"Monthly electricity bill about ₹{p['bill']:,}"
    lead, _ = capture_lead(db, {"type": "b2c", "name": p["name"], "phone": p["phone"], "email": email, "locality": p["locality"], "city": p["city"], "campaign_id": c.id, "ad_id": ad.id if ad else None,
                                "source": "meta_lead_form" if c.channel == "meta_ads" else "landing_page", "attributes": attrs, "timeline": p["timeline"]},
                           consent={"phone": True, "whatsapp": p["r"].random() < .7, "email": bool(email) and e.random() < .8}, wording="I agree to be contacted about my enquiry.", requirement=need)
    return lead


def _chat_lead(db: Session, c: Campaign, seed: str, story: str) -> None:
    """A visitor who talks to the real assistant."""
    from growthos.agent.sales import handle_message, receive_whatsapp, schedule_inbound_followup
    from growthos.services.messaging import get_conversation

    p, ind = _persona(db, story), get_industry(get_org(db).industry)
    whatsapp = p["r"].random() < .4
    tamil = p["r"].random() < .25
    if ind.estimator:
        lines = [f"என் மாத மின் கட்டணம் ₹{p['bill']}. எவ்வளவு சேமிக்கலாம்?" if tamil else f"Hi, my monthly electricity bill is ₹{p['bill']}. How much could I save?"]
    else:
        lines = ["வணக்கம், உங்கள் சேவை பற்றி தெரிந்து கொள்ள வேண்டும்" if tamil else "Hi, I would like to know more about your services"]
    lines.append(f"{p['name']}, {p['phone']}, {p['locality']}")
    if p["r"].random() < .5:
        lines += ["நேரில் வர முடியுமா?" if tamil else "Can someone visit?", "1"]
    if whatsapp:
        for i, line in enumerate(lines):
            receive_whatsapp(db, p["phone"], p["name"], line, f"sim-{seed}-{i}", c.id)
            db.flush()
        return
    conv = get_conversation(db, channel="web", external_id=f"sim-{seed}", campaign_id=c.id)
    conv.state = {"city": p["city"]}
    for i, line in enumerate(lines):
        handle_message(db, conv, line, external_id=f"sim-{seed}-{i}")
        db.flush()
    schedule_inbound_followup(db, conv)


# How each version and each audience does in the demo: (clicks, enquiries). Uneven on purpose, so there is something to improve.
VERSIONS = ((1.0, 1.0), (.42, .3), (1.15, 1.25), (.8, .7))
AUDIENCES = (1.35, .55, .8)


def _meta_day(db: Session, c: Campaign, story: str, elapsed: int, day: date) -> int:
    """One day for a Meta campaign: spend by audience within its own budget, then clicks and enquiries by advert."""
    rows, day_total, created = [], [0, 0, 0.0, 0, 0], 0
    for s in db.scalars(select(AdSet).where(AdSet.campaign_id == c.id, AdSet.status == "active").order_by(AdSet.position)):
        ads = list(db.scalars(select(Ad).where(Ad.ad_set_id == s.id, Ad.status == "active").order_by(Ad.position)))
        used = db.scalar(select(func.coalesce(func.sum(AdMetricDaily.spend), 0)).join(Ad, Ad.id == AdMetricDaily.ad_id).where(Ad.ad_set_id == s.id)) or 0
        left, r = float(s.budget - used), rng(story, elapsed, s.position, "meta")
        money = min(left, left / max(1, int(c.audience["days"]) - elapsed) * r.uniform(.86, 1.0))
        if money < 1 or not ads:
            continue
        weight = [.5 + VERSIONS[a.position % 4][0] for a in ads]
        for a, w in zip(ads, weight, strict=True):
            pull, ask = VERSIONS[a.position % 4]
            spend = int(money * w / sum(weight) * 100) / 100
            clicks = round(spend / (13 / pull ** .5 * r.uniform(.8, 1.25)))
            views = round(max(1, clicks) / (.014 * pull * r.uniform(.85, 1.15)))
            engaged, reach = clicks + round(views * r.uniform(.008, .02)), round(views * r.uniform(.62, .8))
            rows.append(AdMetrics(day, views, clicks, spend, reach, engaged, a.provider_ref or ""))
            day_total = [x + y for x, y in zip(day_total, (views, clicks, spend, reach, engaged), strict=True)]
            for i in range(sum(r.random() < .024 * ask * AUDIENCES[s.position % 3] for _ in range(clicks))):
                _form_lead(db, c, f"{story}:{elapsed}:{s.position}:{a.position}:{i}", a)
                created += 1
    camp.store_metrics(db, c, [AdMetrics(day, int(day_total[0]), int(day_total[1]), round(day_total[2], 2), round(day_total[3] * .9), int(day_total[4]))])
    meta_ads.store_ad_metrics(db, c, rows)
    camp.enforce_budget(db, c)
    return created


def simulate_posts_day(db: Session) -> int:
    """Enquiries that organic posts bring through the link in the Facebook post."""
    created, t = 0, now(db)
    for p in list(db.scalars(select(SocialPost).where(SocialPost.status == "published", SocialPost.platform == "facebook", SocialPost.published_at > t - timedelta(days=4)).order_by(SocialPost.published_at))):
        c = db.get_one(Campaign, p.campaign_id)
        story = f"{get_org(db).slug}:post:{p.caption[:60]}:{(t - (p.published_at or t)).days}"
        if rng(story).random() < .09:
            _form_lead(db, c, story)
            created += 1
    return created


def simulate_ads_day(db: Session) -> int:
    """One day of spend and enquiries for each live advertising campaign."""
    created = 0
    day = now(db).date()
    for c in list(db.scalars(select(Campaign).where(Campaign.status == "active", Campaign.channel.in_(camp.ADS)))):
        google = c.channel == "google_ads"
        # Keyed on names and elapsed days, never on random ids, so a demo tells the same story every time it is built.
        story, start = f"{get_org(db).slug}:{c.channel}:{c.name}", (c.started_at or c.created_at).date()
        if db.scalar(select(AdSet.id).where(AdSet.campaign_id == c.id).limit(1)):
            created += _meta_day(db, c, story, (day - start).days, day)
            continue
        cls: type[SimAds] = SimGoogleAds if google else SimMetaAds
        rows = cls({"daily_budget": float(c.daily_budget), "cpc": 32.0 if google else 13.0, "ctr": .055 if google else .014, "story": story, "story_start": start}).metrics(c.provider_ref or str(c.id), day, day)
        camp.store_metrics(db, c, rows)
        r = rng(story, (day - start).days, "leads")
        n = sum(r.random() < (.055 if google else .02) for _ in range(rows[0].clicks))
        for i in range(n):
            seed = f"{c.id.hex[:8]}-{day}-{i}"
            if google and r.random() < .45:
                _chat_lead(db, c, seed, f"{story}:{(day - start).days}:{i}")
            else:
                _form_lead(db, c, f"{story}:{(day - start).days}:{i}")
            created += 1
        if c.landing_page_id and (page := db.get(LandingPage, c.landing_page_id)):
            page.views += rows[0].clicks
        camp.enforce_budget(db, c)
    return created


def advance_day(db: Session) -> dict[str, int]:
    """Move the demo clock forward one day and let everything due happen."""
    from growthos.services import autopilot, followups, optimiser, social

    _guard(db)
    org = get_org(db)
    org.demo_clock_days += 1
    db.flush()
    db.info.pop("clock_days", None)
    if org.automation_paused:
        return {"new_leads": 0, "follow_ups_sent": 0, "replies": 0, "posts": 0, "ad_changes": 0}
    leads = simulate_ads_day(db)
    db.commit()
    posts = sum(social.publish(db, pid) == "published" for pid in social.due_ids(db))
    leads += simulate_posts_day(db)
    social.refresh_insights(db)
    changes = autopilot.tune_all(db)
    for c in list(db.scalars(select(Campaign).where(Campaign.channel == "email", Campaign.status == "active"))):
        camp.send_campaign_batch(db, c.id)
    sent = followups.process_due(db)["sent"]
    replies = process_events(db)
    optimiser.auto_rules(db)
    optimiser.generate(db)
    if plan := autopilot.fill_calendar(db):
        camp.execute_approval(db, plan.id)
    autopilot.draft_campaign(db)
    return {"new_leads": leads, "follow_ups_sent": sent, "replies": replies, "posts": posts, "ad_changes": changes}
