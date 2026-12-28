"""Deterministic lead scoring.

Each factor yields 0..1 or None when nothing is known. Unknown factors count at a neutral 0.35 instead of
being ignored, so a lead cannot score highly just because little is known about it. Data confidence is
reported separately, and buying intent is a separate field altogether.
"""
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growthos.adapters.geo import CITY_CENTRES, neighbourhoods
from growthos.core.db import now
from growthos.industries.base import get_industry
from growthos.models import BusinessProfile, Evidence, Lead, MarketArea, Message
from growthos.services.common import get_org

UNKNOWN = 0.35
STRONG = 70  # "strong match" wherever the product says so
OUT_OF_AREA_CAP = 40  # interest cannot make up for a place you do not serve
DEFAULT_WEIGHTS: dict[str, dict[str, int]] = {
    "b2b": {"fit": 22, "serviceability": 18, "need": 20, "suitability": 18, "contact": 12, "engagement": 10},
    "b2c": {"stated_interest": 26, "serviceability": 18, "need": 16, "suitability": 12, "contact": 10, "engagement": 6, "timeline": 12},
}
LABELS = {"fit": "Product-market fit", "serviceability": "In your service area", "need": "Evidence of need",
          "suitability": "Property or business suitability", "contact": "Contact quality", "engagement": "Engagement",
          "stated_interest": "Interest they stated", "timeline": "Purchase timeline"}
MISSING_HINT = {"need": "No evidence of need yet", "suitability": "Suitability not assessed", "contact": "No verified contact",
                "engagement": "Not contacted yet", "timeline": "Purchase timeline not known", "serviceability": "Not sure they are in your service area",
                "stated_interest": "Has not told us what they need", "fit": "Business type not matched to an ideal customer"}


def weights(db: Session, kind: str) -> dict[str, int]:
    custom = (get_org(db).settings.get("scoring") or {}).get(kind) or {}
    return {k: int(custom.get(k, v)) for k, v in DEFAULT_WEIGHTS[kind].items()}


def _known_areas(db: Session, served: list[str]) -> list[str]:
    """Neighbourhood names inside the places this business serves."""
    listed = [n[0] for city in served for n in neighbourhoods(city)]
    return [x.lower() for x in (*listed, *db.scalars(select(MarketArea.name)))]


def _factors(db: Session, lead: Lead, evidence: list[Evidence]) -> dict[str, tuple[float | None, str]]:
    org = get_org(db)
    industry = get_industry(org.industry)
    profile = db.scalar(select(BusinessProfile))
    served = [str(x).lower() for x in (profile.locations if profile else [])]
    place = f"{lead.locality} {lead.city} {lead.address}".lower().strip()
    f: dict[str, tuple[float | None, str]] = {}

    seg = industry.segment(lead.category)
    f["fit"] = (seg.fit, f"{seg.label} are one of your ideal customer groups") if seg else (None, "")
    if not place or not served:
        f["serviceability"] = (None, "")
    elif any(s in place for s in (*served, *_known_areas(db, served))):
        f["serviceability"] = (1.0, f"{lead.locality or lead.city} is in your service area")
    elif lead.city.strip() or any(c in place for c in CITY_CENTRES):
        f["serviceability"] = (0.0, "Outside your listed service area")
    else:
        # People often give only a neighbourhood. One we do not recognise is unknown, not outside.
        f["serviceability"] = (None, "")

    signals = [e for e in evidence if e.kind in ("signal", "stated")]
    f["need"] = (min(1.0, .45 + .25 * len(signals)), signals[0].claim) if signals else (None, "")
    f["suitability"] = industry.suitability(dict(lead.attributes), lead.type) if industry.suitability else (None, "")
    if lead.email_status == "invalid" and not lead.phone:
        f["contact"] = (0.0, "The only email on file is invalid")
    elif lead.email and lead.email_status == "valid":
        f["contact"] = (1.0, "Verified email address")
    elif lead.phone or lead.email:
        f["contact"] = (.6, "Has a phone number" if lead.phone else "Has an email that is not verified")
    else:
        f["contact"] = (None, "")

    recent = now(db) - timedelta(days=60)
    replies = db.scalar(select(func.count()).select_from(Message).where(Message.lead_id == lead.id, Message.direction == "in", Message.at >= recent)) or 0
    sent = db.scalar(select(func.count()).select_from(Message).where(Message.lead_id == lead.id, Message.direction == "out", Message.status.in_(("sent", "delivered")))) or 0
    f["engagement"] = (min(1.0, .6 + .1 * replies), f"Replied {replies} time{'s' if replies != 1 else ''}") if replies else (
        (.2, "No reply so far") if sent else (None, ""))
    f["stated_interest"] = {"stated": (1.0, "Told us they are interested"), "engaged": (.55, "Has engaged with us")}.get(lead.intent, (None, ""))
    t = lead.timeline.lower()
    if not t:
        f["timeline"] = (None, "")
    elif re.search(r"\bnow\b|immediate|week|asap|this month|within a month|உடன", t):
        f["timeline"] = (1.0, f"Wants to start: {lead.timeline}")
    elif "month" in t or "மாத" in t:
        f["timeline"] = (.7, f"Timeline: {lead.timeline}")
    else:
        f["timeline"] = (.3, f"Timeline: {lead.timeline}")
    return f


def score_lead(db: Session, lead: Lead) -> Lead:
    db.flush()
    evidence = list(db.scalars(select(Evidence).where(Evidence.lead_id == lead.id)))
    w = weights(db, lead.type)
    raw = _factors(db, lead, evidence)
    total = sum(w.values()) or 1
    factors: list[dict[str, Any]] = []
    points, known = 0.0, 0
    for key, weight in w.items():
        value, reason = raw[key]
        if value is not None:
            known += weight
        points += weight * (UNKNOWN if value is None else value)
        factors.append({"key": key, "label": LABELS[key], "weight": weight, "value": value, "reason": reason or MISSING_HINT[key]})
    trust = sum(e.confidence for e in evidence) / len(evidence) / 100 if evidence else .5
    lead.score = round(100 * points / total)
    if raw["serviceability"][0] == 0:
        lead.score = min(lead.score, OUT_OF_AREA_CAP)
    lead.confidence = round(100 * known / total * (.5 + .5 * trust))
    missing = [MISSING_HINT[f["key"]] for f in factors if f["value"] is None]
    channel, action = recommend(lead)
    previous = lead.score_detail.get("explanation") if lead.score_detail.get("explained_by") not in (None, "rules") else None
    lead.score_detail = {"factors": factors, "missing": missing, "channel": channel, "next_action": action,
                         "explanation": previous or explain(lead, factors), "explained_by": lead.score_detail.get("explained_by", "rules"),
                         "intent_note": INTENT_NOTE[lead.intent]}
    if lead.stage == "discovered" and lead.score >= int(get_org(db).settings.get("qualify_at", 65)) and lead.confidence >= 45:
        lead.stage = "qualified"
    db.flush()
    return lead


INTENT_NOTE = {"none": "Predicted fit only. They have not expressed interest.", "engaged": "Has responded, but has not confirmed interest.",
               "stated": "They told us they are interested."}


def explain(lead: Lead, factors: list[dict[str, Any]]) -> str:
    good = sorted((f for f in factors if (f["value"] or 0) >= .6), key=lambda f: -f["weight"] * f["value"])[:3]
    weak = [f for f in factors if f["value"] is not None and f["value"] < .4][:1]
    if not good:
        return "Not enough is known yet to say whether this is a good prospect."
    text = ". ".join(g["reason"] for g in good) + "."
    return text + (f" Watch out for this: {weak[0]['reason']}." if weak else "")


def recommend(lead: Lead) -> tuple[str, str]:
    """(channel, next action). Consent rules for each channel are enforced again when sending."""
    if lead.stage in ("won", "lost"):
        return "none", "Ask for a referral" if lead.stage == "won" else "No action needed"
    if lead.stage == "appointment":
        return "phone", "Prepare for the appointment"
    if lead.stage == "proposal":
        return "phone", "Follow up on the proposal"
    if lead.type == "b2c":
        return ("whatsapp" if lead.phone else "email"), ("Offer an appointment" if lead.intent == "stated" else "Ask what they need")
    if lead.email and lead.email_status in ("valid", "accept_all"):
        return "email", "Reply and offer a site visit" if lead.intent != "none" else "Send a personalised introduction"
    if lead.phone:
        return "phone", "Call the main number and ask for the decision-maker"
    return "research", "Find a contact for this business"
