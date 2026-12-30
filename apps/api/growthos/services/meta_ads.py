"""Paid campaigns on Facebook and Instagram: drafting, audiences, adverts and results for each of them.

One campaign holds up to three audiences, and every audience shows every version of the advert. The approved
total is divided between the audiences, so their budgets always add up to no more than the owner agreed to.
"""
import uuid
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any

from sqlalchemy import Text, cast, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from growthos.adapters.geo import centre, neighbourhoods
from growthos.adapters.registry import credentials, org_mode
from growthos.agent.llm import LLM, Usage
from growthos.core.db import now, org_of
from growthos.core.errors import IntegrationNotConfigured, Invalid
from growthos.models import (
    Ad,
    AdMetricDaily,
    AdSet,
    BusinessProfile,
    Campaign,
    Lead,
    MarketArea,
    MediaAsset,
    MediaJob,
)
from growthos.services import ai_media, creative, meta_policy
from growthos.services.analytics import is_qualified
from growthos.services.content import MetaAdsContent

PAISA = Decimal("0.01")
LEAST_DAILY = Decimal(100)  # below this an audience gathers too few results to judge

ADS_RULES = (
    "Write a Facebook and Instagram lead advert with two further versions in `variants` that each try a clearly different angle, so they can be compared. Describe the service, never the reader: do not imply you know "
    "anything personal about them. No guarantees, no before-and-after claims, no invented prices or numbers. For each version fill in `design`: a headline of at most eight words for the picture, using the "
    "statement, question or checklist template unless told otherwise below (a checklist needs three to five short points). Use the photo template only with an id from `photos`. Suggest one to three `audiences` from the areas given, each with a "
    "plain name, and use ages only where they matter. Leave image_hash and media_id empty. Set special_category if the advert offers loans, jobs or housing. ")


def write_ads(db: Session, llm: LLM, facts: dict[str, Any]) -> tuple[dict[str, Any], Usage]:
    """Ask the model for an advert with alternatives, and once more if it breaks one of Meta's rules."""
    photos = {str(m.id): m.name for m in db.scalars(select(MediaAsset).where(MediaAsset.kind == "photo").order_by(MediaAsset.created_at.desc()).limit(20))}
    ai = ai_media.uses(db)
    rules = ADS_RULES + ai_media.picture_rules(ai["ai_pictures"])
    data, total, note, found = {**facts, **ai, "photos": [{"id": k, "shows": v} for k, v in photos.items()]}, Usage(), "", []
    for _ in range(2):
        got, usage = llm.structured("meta_ads", rules + note, data, MetaAdsContent)
        total = Usage(total.tokens_in + usage.tokens_in, total.tokens_out + usage.tokens_out, total.cost + usage.cost)
        body = got.model_dump()
        for v in (body, *body["variants"]):
            v["media_id"] = v["media_job"] = ""
            if v["design"]["template"] == "ai" and not (ai["ai_pictures"] and v["design"]["scene"].strip()):
                v["design"] |= {"template": "statement", "scene": ""}
            if v["design"]["template"] == "photo" and v["design"]["photo_id"] not in photos:
                v["design"] |= {"template": "statement", "photo_id": ""}
        body["image_hash"] = ""
        found = meta_policy.ad_problems(body)
        if not found:
            return body, total
        note = " Your last answer broke these rules, so fix them: " + " ".join(found)
    raise Invalid(found[0])


def afford(content: dict[str, Any], budget: Decimal, days: int) -> dict[str, Any]:
    """Compare audiences only when each can get enough money to say something. Otherwise use one for all areas."""
    many = content.get("audiences") or []
    return content if len(many) < 2 or budget / max(1, days) / len(many) >= LEAST_DAILY else {**content, "audiences": []}


def _points(db: Session, names: list[str], known: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    cities = [str(x) for x in db.scalar(select(BusinessProfile.locations)) or []]
    places = {n.lower(): (n, lat, lng) for city in cities for n, lat, lng, _ in neighbourhoods(city) if centre(city)}
    places |= {a.name.lower(): (a.name, a.lat, a.lng) for a in db.scalars(select(MarketArea).where(MarketArea.lat.is_not(None)))}
    points, unknown = [], []
    for name in names:
        low = name.strip().lower()
        if low in known:
            points.append(known[low])
        elif low in places:
            n, lat, lng = places[low]
            points.append({"name": n, "lat": lat, "lng": lng, "radius_km": 4})
        elif at := centre(name):
            points.append({"name": name, "lat": at[0], "lng": at[1], "radius_km": 20})
        else:
            unknown.append(name)
    return points, unknown


def prepare(db: Session, content: dict[str, Any], audience: dict[str, Any], budget: Decimal, days: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Draw the pictures and turn area names into places on the map, so the owner approves the finished thing."""
    content = MetaAdsContent.model_validate(creative.prepare_ads(db, content)).model_dump()
    special = content["special_category"] != "NONE"
    known = {p["name"].lower(): p for p in (audience.get("geo") or {}).get("points", []) if p.get("name")}
    cities = [str(x) for x in db.scalar(select(BusinessProfile.locations)) or []]
    wanted = content["audiences"] or [{"name": "All target areas", "areas": audience.get("areas") or cities[:1], "age_min": audience.get("age_min", 25), "age_max": 65}]
    out, seen = [], set()
    for a in wanted:
        points, unknown = _points(db, a["areas"] or cities[:1], known)
        if special:  # Meta does not allow narrow targeting here
            a = {**a, "age_min": 18, "age_max": 65}
            points = [{**p, "radius_km": max(25, p["radius_km"])} for p in points]
        key = (tuple(sorted(p["name"] for p in points)), a["age_min"], a["age_max"])
        if key in seen:
            continue  # the same people twice would only bid against each other
        seen.add(key)
        out.append({"name": a["name"], "areas": [p["name"] for p in points], "points": points, "unknown": unknown, "age_min": a["age_min"], "age_max": a["age_max"]})
    if len(out) > 1 and budget / days / len(out) < LEAST_DAILY:
        raise Invalid(f"\u20b9{budget:,.0f} over {days} days is too little for {len(out)} audiences. Each needs at least \u20b9{LEAST_DAILY} a day. Use fewer audiences, fewer days or a larger budget.")
    return content, {**audience, "audiences": out}


def media_ready(db: Session, job: MediaJob) -> None:
    """A picture is finished. Put it into the campaigns that wait for it."""
    from growthos.services import campaigns as camp

    for c in db.scalars(select(Campaign).where(Campaign.channel == "meta_ads", Campaign.status.in_(("draft", "pending_approval", "failed")), cast(Campaign.content, Text).contains(str(job.id))).with_for_update()):
        c.content = MetaAdsContent.model_validate(creative.prepare_ads(db, dict(c.content), order=False)).model_dump()
        camp.refresh_approval(db, c)


def require_ready(db: Session, c: Campaign) -> None:
    audiences = list(c.audience.get("audiences") or [])
    meta_policy.require(meta_policy.ad_problems(dict(c.content), audiences))


def require_account(db: Session) -> None:
    """Say what is missing before the owner approves, not when the campaign should start."""
    if org_mode(db) == "demo":
        return
    creds = credentials(db, "meta_ads")
    if not creds:
        raise IntegrationNotConfigured("Connect your Facebook Page and ad account first, in Integrations.", provider="meta_ads")
    if not creds.get("ad_account_id") or not creds.get("lead_form_id"):
        raise IntegrationNotConfigured("Adverts need an ad account and a lead form ID. Add them in Integrations, under Facebook and Instagram.", provider="meta_ads")


def versions(content: dict[str, Any]) -> list[dict[str, Any]]:
    # media_job is left out: a launch only happens once every picture is finished
    keys = ("primary_text", "headline", "description", "cta", "design", "media_id")
    first = {k: content.get(k) for k in keys} | ({"image_hash": content["image_hash"]} if content.get("image_hash") else {})
    return [first, *({k: v.get(k) for k in keys} for v in content.get("variants") or [])]


def split(total: Decimal, parts: int) -> list[Decimal]:
    """Equal shares in whole paise. What does not divide goes to the first, so the sum is exactly the total."""
    share = (total / parts).quantize(PAISA, ROUND_DOWN)
    return [total - share * (parts - 1), *[share] * (parts - 1)]


def build(db: Session, c: Campaign) -> list[dict[str, Any]]:
    """Create the audience and advert rows, and describe them for the provider. A repeated launch starts from
    clean rows; the provider recognises the repeated requests, so nothing is created there twice."""
    db.execute(delete(AdSet).where(AdSet.campaign_id == c.id))
    audiences, sets = list(c.audience.get("audiences") or []), []
    if not audiences:
        raise Invalid("Choose at least one audience for this campaign")
    for i, (a, money) in enumerate(zip(audiences, split(Decimal(c.budget_total), len(audiences)), strict=True)):
        s = AdSet(org_id=org_of(db), campaign_id=c.id, position=i, name=a["name"], audience=a, budget=money, created_at=now(db))
        db.add(s)
        db.flush()
        for j, v in enumerate(versions(dict(c.content))):
            db.add(Ad(org_id=org_of(db), campaign_id=c.id, ad_set_id=s.id, position=j, name=v["headline"], creative=v, created_at=now(db)))
        sets.append(s)
    db.flush()
    out = []
    for s in sets:
        ads = db.scalars(select(Ad).where(Ad.ad_set_id == s.id).order_by(Ad.position))
        out.append({"key": f"s{s.position}", "name": s.name, "audience": dict(s.audience), "budget": float(s.budget),
                    "ads": [{"key": f"s{s.position}a{a.position}", "name": a.name, "creative": dict(a.creative), "image": _image(db, a.creative.get("media_id"))} for a in ads]})
    return out


def _image(db: Session, media_id: Any) -> bytes | None:
    row = db.get(MediaAsset, uuid.UUID(media_id)) if media_id else None
    return row.data if row else None


def save_refs(db: Session, c: Campaign, refs: dict[str, str]) -> None:
    for s in db.scalars(select(AdSet).where(AdSet.campaign_id == c.id)):
        s.provider_ref = refs.get(f"s{s.position}") or s.provider_ref
        for a in db.scalars(select(Ad).where(Ad.ad_set_id == s.id)):
            a.provider_ref = refs.get(f"s{s.position}a{a.position}") or a.provider_ref
    db.flush()


def store_ad_metrics(db: Session, c: Campaign, rows: list[Any]) -> None:
    ids = {ref: id_ for ref, id_ in db.execute(select(Ad.provider_ref, Ad.id).where(Ad.campaign_id == c.id)).all()}
    for m in rows:
        if m.ad not in ids:
            continue
        ins = insert(AdMetricDaily).values(org_id=org_of(db), ad_id=ids[m.ad], day=m.day, impressions=m.impressions, reach=m.reach, clicks=m.clicks, engagements=m.engagements, spend=Decimal(str(m.spend)))
        db.execute(ins.on_conflict_do_update(index_elements=["ad_id", "day"], set_={k: getattr(ins.excluded, k) for k in ("impressions", "reach", "clicks", "engagements", "spend")}))
    db.flush()


def sync(db: Session, c: Campaign, adapter: Any) -> None:
    """Results for each advert, plus what Meta's review decided."""
    if not c.provider_ref or not db.scalar(select(AdSet.id).where(AdSet.campaign_id == c.id).limit(1)):
        return
    today = now(db).date()
    store_ad_metrics(db, c, adapter.ad_metrics(c.provider_ref, max(today - timedelta(days=7), (c.started_at or now(db)).date()), today))
    refused = [ref for ref, status in adapter.review(c.provider_ref).items() if status == "DISAPPROVED"]
    names = list(db.scalars(select(Ad.name).where(Ad.campaign_id == c.id, Ad.provider_ref.in_(refused)))) if refused else []
    c.last_error = f"Meta did not approve: {', '.join(dict.fromkeys(names))}. See the reason in Meta Ads Manager." if names else ""


def performance(db: Session, c: Campaign) -> list[dict[str, Any]]:
    """Results so far for every audience and advert in a campaign. Money here is what Meta reported."""
    totals = {row[0]: row[1:] for row in db.execute(select(
        AdMetricDaily.ad_id, func.sum(AdMetricDaily.impressions), func.sum(AdMetricDaily.clicks), func.sum(AdMetricDaily.spend), func.sum(AdMetricDaily.engagements), func.sum(AdMetricDaily.reach))
        .join(Ad, Ad.id == AdMetricDaily.ad_id).where(Ad.campaign_id == c.id).group_by(AdMetricDaily.ad_id)).all()}
    leads: dict[uuid.UUID, list[Lead]] = defaultdict(list)
    for x in db.scalars(select(Lead).where(Lead.campaign_id == c.id, Lead.ad_id.is_not(None))):
        leads[x.ad_id].append(x)  # type: ignore[index]

    def figures(ids: list[uuid.UUID]) -> dict[str, Any]:
        rows = [totals[i] for i in ids if i in totals]
        views, clicks, engaged, reach = (sum(int(r[k]) for r in rows) for k in (0, 1, 3, 4))
        spend = sum((Decimal(r[2]) for r in rows), Decimal(0))
        got = [x for i in ids for x in leads.get(i, [])]
        won = [x for x in got if x.stage == "won"]
        return {"impressions": views, "clicks": clicks, "engagements": engaged, "reach": reach, "spend": float(spend), "leads": len(got), "qualified": sum(is_qualified(x) for x in got), "won": len(won),
                "revenue": float(sum((x.deal_value for x in won), Decimal(0))), "ctr": round(clicks / views, 4) if views else None, "cost_per_lead": round(float(spend) / len(got), 2) if got and spend else None}

    out = []
    for s in db.scalars(select(AdSet).where(AdSet.campaign_id == c.id).order_by(AdSet.position)):
        ads = list(db.scalars(select(Ad).where(Ad.ad_set_id == s.id).order_by(Ad.position)))
        out.append({"id": str(s.id), "name": s.name, "status": s.status, "budget": float(s.budget), "areas": s.audience.get("areas", []), "age_min": s.audience.get("age_min"), "age_max": s.audience.get("age_max"),
                    **figures([a.id for a in ads]),
                    "ads": [{"id": str(a.id), "name": a.name, "status": a.status, "media_id": a.creative.get("media_id") or None, "headline": a.creative.get("headline"), "text": a.creative.get("primary_text"), **figures([a.id])} for a in ads]})
    return out
