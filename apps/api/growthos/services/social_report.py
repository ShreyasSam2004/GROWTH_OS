"""One set of figures for Facebook and Instagram, organic and paid together.

Reach adds up daily or per-post figures, so someone who saw two posts is counted twice; the interface says so.
Leads, sales and money come from our own records. Meta's figures are shown as Meta reports them.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.core.db import now
from growthos.models import AdChange, Campaign, Lead, MetricDaily, SocialPost
from growthos.services import meta_ads
from growthos.services.analytics import is_qualified


def _sums(leads: list[Lead], spend: Decimal) -> dict[str, Any]:
    won = [x for x in leads if x.stage == "won"]
    revenue = float(sum((x.deal_value for x in won), Decimal(0)))
    money = float(spend)
    return {"leads": len(leads), "qualified": sum(is_qualified(x) for x in leads), "conversions": len(won), "revenue": revenue, "spend": money,
            "cost_per_lead": round(money / len(leads), 2) if leads and money else None, "acquisition_cost": round(money / len(won), 2) if won and money else None,
            "roi": round((revenue - money) / money, 2) if money else None}


def results(db: Session, days: int = 30) -> dict[str, Any]:
    t = now(db)
    first = (t - timedelta(days=days - 1)).date()
    since = datetime.combine(first, time.min, t.tzinfo)
    campaigns = {c.id: c for c in db.scalars(select(Campaign).where(Campaign.channel.in_(("meta_ads", "social"))))}
    paid_ids = {i for i, c in campaigns.items() if c.channel == "meta_ads"}
    leads = [x for x in db.scalars(select(Lead).where(Lead.campaign_id.in_(list(campaigns)), Lead.created_at >= since))] if campaigns else []
    daily: dict[Any, dict[str, Any]] = {first + timedelta(days=i): {"organic_reach": 0, "paid_reach": 0, "engagements": 0, "leads": 0, "spend": 0.0} for i in range(days)}
    paid: dict[str, Any] = {"reach": 0, "engagements": 0, "clicks": 0, "impressions": 0}
    spend = Decimal(0)
    spend_by: defaultdict[Any, Decimal] = defaultdict(Decimal)
    for m in db.scalars(select(MetricDaily).where(MetricDaily.day >= first, MetricDaily.campaign_id.in_(list(paid_ids)))) if paid_ids else []:
        for k in paid:
            paid[k] += getattr(m, k)
        spend += m.spend
        spend_by[m.campaign_id] += m.spend
        if m.day in daily:
            daily[m.day]["paid_reach"] += m.reach
            daily[m.day]["engagements"] += m.engagements
            daily[m.day]["spend"] += float(m.spend)
    posts = list(db.scalars(select(SocialPost).where(SocialPost.status == "published", SocialPost.published_at >= since).order_by(SocialPost.published_at.desc())))
    organic = {"reach": 0, "engagements": 0, "posts": len(posts), "measured": sum("reach" in p.metrics for p in posts)}
    for p in posts:
        reach, engaged = int(p.metrics.get("reach", 0)), int(p.metrics.get("engagements", 0))
        organic["reach"] += reach
        organic["engagements"] += engaged
        if p.published_at and (d := p.published_at.date()) in daily:
            daily[d]["organic_reach"] += reach
            daily[d]["engagements"] += engaged
    for x in leads:
        if (d := x.created_at.date()) in daily:
            daily[d]["leads"] += 1
    paid_leads, organic_leads = [x for x in leads if x.campaign_id in paid_ids], [x for x in leads if x.campaign_id not in paid_ids]
    live = sorted((c for c in campaigns.values() if c.channel == "meta_ads" and c.status in ("active", "paused", "launching", "completed")), key=lambda c: (c.status != "active", -(c.started_at or c.created_at).timestamp()))
    # Adverts are judged on their own results. Organic enquiries cost nothing and would flatter them.
    ads = _sums(paid_leads, spend)
    both = _sums(leads, spend)
    return {
        "days": days, "since": first.isoformat(),
        "totals": {**both, "reach": paid["reach"] + organic["reach"], "engagements": paid["engagements"] + organic["engagements"], **{k: ads[k] for k in ("cost_per_lead", "acquisition_cost", "roi")}},
        "paid": {**paid, **ads}, "organic": {**organic, **_sums(organic_leads, Decimal(0))},
        "daily": [{"day": d.isoformat(), **v} for d, v in daily.items()],
        "best_posts": [post_brief(p) for p in sorted((p for p in posts if p.metrics.get("reach")), key=lambda p: -p.metrics.get("engagements", 0))[:6]],
        "campaigns": [{"id": str(c.id), "name": c.name, "status": c.status, "budget": float(c.budget_total), "started_at": c.started_at, "last_error": c.last_error, "period_spend": float(spend_by[c.id]), "audiences": meta_ads.performance(db, c)} for c in live[:12]],
        "changes": [{"id": str(x.id), "campaign_id": str(x.campaign_id), "campaign": campaigns[x.campaign_id].name if x.campaign_id in campaigns else "", "kind": x.kind, "title": x.title, "reason": x.reason, "evidence": x.evidence,
                     "amount": float(x.amount), "at": x.at} for x in db.scalars(select(AdChange).where(AdChange.at >= since).order_by(AdChange.at.desc()).limit(40))]}


def post_brief(p: SocialPost) -> dict[str, Any]:
    return {"id": str(p.id), "platform": p.platform, "format": p.format, "caption": p.caption, "media_id": str(p.media_id) if p.media_id else None, "permalink": p.permalink, "published_at": p.published_at, "metrics": dict(p.metrics)}
