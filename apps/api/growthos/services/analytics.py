"""Performance measures. Attribution is first touch: a customer belongs to the campaign that first
produced or contacted them. These are associations, not proof that a campaign caused a sale."""
import math
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from growthos.core.db import now
from growthos.models import STAGES, Appointment, Campaign, Lead, Message, MetricDaily

QUALIFIED_AT = 50
MIN_RESULTS = 5  # fewer qualified leads than this is reported as limited data


def is_qualified(lead: Lead) -> bool:
    """A qualified lead told us they are interested and scores at least 50."""
    return lead.intent == "stated" and lead.score >= QUALIFIED_AT


def _ratio(a: Decimal | float, b: int | float | Decimal) -> float | None:
    return round(float(a) / float(b), 2) if b else None


def _bucket(leads: list[Lead], spend: Decimal, met: set[Any]) -> dict[str, Any]:
    won = [x for x in leads if x.stage == "won"]
    revenue = sum((x.deal_value for x in won), Decimal(0))
    qualified = sum(is_qualified(x) for x in leads)
    return {"leads": len(leads), "qualified": qualified, "appointments": sum(x.id in met for x in leads), "won": len(won),
            "revenue": float(revenue), "spend": float(spend), "cost_per_qualified": _ratio(spend, qualified) if spend else None,
            "acquisition_cost": _ratio(spend, len(won)) if spend else None, "roas": _ratio(revenue, spend) if spend else None,
            "enough_data": qualified >= MIN_RESULTS}


def report(db: Session, days: int = 30) -> dict[str, Any]:
    t = now(db)
    since_day = (t - timedelta(days=days - 1)).date()
    since = datetime.combine(since_day, time.min, t.tzinfo)
    # People count from their enquiry. Businesses we approached count from their first reply, because finding them is not a result.
    replied = {lid: at for lid, at in db.execute(select(Message.lead_id, func.min(Message.at)).join(Lead, Lead.id == Message.lead_id).where(
        Lead.type == "b2b", Message.direction == "in", Message.meta["auto_reply"].astext.is_distinct_from("true")).group_by(Message.lead_id)).all()}
    entered = {x.id: (x, replied.get(x.id, x.created_at)) for x in db.scalars(select(Lead).where(or_(Lead.created_at >= since, Lead.id.in_(list(replied)))))}
    leads = [x for x, at in entered.values() if at >= since]
    campaigns = {c.id: c for c in db.scalars(select(Campaign))}
    metrics = list(db.scalars(select(MetricDaily).where(MetricDaily.day >= since_day)))
    met = set(db.scalars(select(Appointment.lead_id).where(Appointment.status.in_(("booked", "completed")))))
    spend_by: dict[Any, Decimal] = defaultdict(Decimal)
    traffic: dict[Any, list[int]] = defaultdict(lambda: [0, 0])
    daily: dict[Any, dict[str, float]] = {since_day + timedelta(days=i): {"spend": 0.0, "leads": 0, "qualified": 0} for i in range(days)}
    for m in metrics:
        spend_by[m.campaign_id] += m.spend
        traffic[m.campaign_id][0] += m.impressions
        traffic[m.campaign_id][1] += m.clicks
        if m.day in daily:
            daily[m.day]["spend"] += float(m.spend)
    inbound = [x for x in leads if x.intent != "none" or x.type == "b2c"]
    for x in inbound:
        d = entered[x.id][1].date()
        if d in daily:
            daily[d]["leads"] += 1
            daily[d]["qualified"] += is_qualified(x)

    def grouped(key: Any, spend: bool = False) -> list[dict[str, Any]]:
        g: dict[Any, list[Lead]] = defaultdict(list)
        for x in leads:
            g[key(x)].append(x)
        return sorted(({"name": str(k or "Not recorded"), **_bucket(v, Decimal(0), met)} for k, v in g.items()), key=lambda r: (-r["qualified"], -r["leads"]))

    by_campaign = []
    for cid, c in campaigns.items():
        mine = [x for x in leads if x.campaign_id == cid]
        if c.status in ("draft", "pending_approval") or not (mine or cid in spend_by or c.status == "active"):
            continue
        by_campaign.append({"id": str(cid), "name": c.name, "channel": c.channel, "status": c.status, "impressions": traffic[cid][0], "clicks": traffic[cid][1],
                            **_bucket(mine, spend_by[cid], met)})
    by_channel: dict[str, list[Lead]] = defaultdict(list)
    channel_spend: dict[str, Decimal] = defaultdict(Decimal)
    for x in leads:
        camp = campaigns.get(x.campaign_id) if x.campaign_id else None
        by_channel[camp.channel if camp else "direct"].append(x)
    for cid, amount in spend_by.items():
        channel_spend[campaigns[cid].channel if cid in campaigns else "direct"] += amount
    sent = db.scalar(select(func.count()).select_from(Message).where(Message.channel == "email", Message.direction == "out", Message.campaign_id.is_not(None),
                                                                     Message.status.in_(("sent", "delivered")), Message.at >= since)) or 0
    replies = db.scalar(select(func.count(func.distinct(Message.lead_id))).where(
        Message.channel == "email", Message.direction == "in", Message.at >= since, Message.meta["auto_reply"].astext.is_distinct_from("true"))) or 0
    total_spend = sum(spend_by.values(), Decimal(0))
    # Cost ratios compare advertising spend only with customers that advertising brought in.
    from_ads = [x for x in leads if x.campaign_id in campaigns and campaigns[x.campaign_id].channel in ("google_ads", "meta_ads")]
    ads = _bucket(from_ads, total_spend, met)
    paid = {k: ads[k] for k in ("cost_per_qualified", "acquisition_cost", "roas")} | {"ad_revenue": ads["revenue"]}
    reached = {s: sum(1 for x in leads if x.stage != "lost" and STAGES.index(x.stage) >= i) for i, s in enumerate(STAGES[:-1])}
    return {
        "days": days, "since": since_day.isoformat(), "totals": {**_bucket(leads, total_spend, met), **paid, "inbound": len(inbound), "emails_sent": sent, "email_replies": replies,
                                                                  "discovered": sum(x.type == "b2b" and x.intent == "none" for x in leads)},
        "daily": [{"day": d.isoformat(), **v} for d, v in daily.items()], "funnel": [{"stage": s, "count": n} for s, n in reached.items()],
        "campaigns": sorted(by_campaign, key=lambda r: (-r["qualified"], -r["spend"])),
        "channels": sorted(({"name": k, **_bucket(by_channel.get(k, []), channel_spend.get(k, Decimal(0)), met)} for k in {*by_channel, *channel_spend}),
                           key=lambda r: -r["qualified"]),
        "areas": grouped(lambda x: x.locality)[:12], "segments": grouped(lambda x: "Businesses" if x.type == "b2b" else "Individuals"),
        "attribution": "First touch: a customer counts towards the campaign that first reached them.",
    }


def compare_rates(a_hits: int, a_n: int, b_hits: int, b_n: int) -> float:
    """Two-sided p-value for a difference between two conversion rates."""
    if not a_n or not b_n:
        return 1.0
    p = (a_hits + b_hits) / (a_n + b_n)
    se = math.sqrt(p * (1 - p) * (1 / a_n + 1 / b_n))
    return 1.0 if se == 0 else math.erfc(abs(a_hits / a_n - b_hits / b_n) / se / math.sqrt(2))


