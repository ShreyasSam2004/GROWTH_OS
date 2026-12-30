"""The single customer record: creation, deduplication, merging, consent and suppression."""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from growthos.adapters.real import domain_of
from growthos.core.db import now, org_of
from growthos.core.errors import Invalid
from growthos.models import (
    STAGES,
    Activity,
    Appointment,
    Consent,
    Contact,
    Conversation,
    Evidence,
    FollowUp,
    Lead,
    LeadIdentity,
    Message,
    PropertyAssessment,
    ReferralLink,
    Suppression,
)
from growthos.services.common import activity, norm_email, norm_phone, slugify
from growthos.services.scoring import score_lead

FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "rediffmail.com", "yahoo.co.in", "proton.me"}
MERGEABLE = ("email", "phone", "website", "address", "locality", "city", "lat", "lng", "category", "timeline", "campaign_id", "ad_id")
SOURCES = {"landing_page": "your landing page", "meta_lead_form": "a Facebook or Instagram form", "web_chat": "website chat", "whatsapp": "WhatsApp", "referral": "a referral link"}
FIELDS = set(MERGEABLE) | {"type", "name", "source", "run_id", "owner_id", "deal_value", "language", "tags", "stage", "intent",
                          "provider_content_expires_at", "email_status"}


def identities_for(data: dict[str, Any]) -> list[tuple[str, str]]:
    """Identifiers strong enough to mean "the same customer"."""
    ids: list[tuple[str, str]] = []
    if data.get("place_ref"):
        ids.append(("place", data["place_ref"]))
    if email := norm_email(data.get("email")):
        ids.append(("email", email))
    if phone := norm_phone(data.get("phone")):
        ids.append(("phone", phone))
    if data.get("type") == "b2b":
        # Chains share a domain across branches, so a domain only identifies a business together with its area.
        domain, area = domain_of(data.get("website")), slugify(data.get("locality") or data.get("city") or "")
        if domain and domain not in FREE_MAIL:
            ids.append(("site", f"{domain}|{area}"))
        if data.get("name"):
            ids.append(("name", f"{slugify(data['name'])}|{area}"))
    return ids


def _match(db: Session, ids: list[tuple[str, str]]) -> list[Lead]:
    found: list[Lead] = []
    for kind, value in ids:
        lead = db.scalar(select(Lead).join(LeadIdentity, LeadIdentity.lead_id == Lead.id).where(
            LeadIdentity.kind == kind, LeadIdentity.value == value))
        if lead and lead not in found:
            found.append(lead)
    return sorted(found, key=lambda x: x.created_at)


def upsert_lead(db: Session, data: dict[str, Any]) -> tuple[Lead, bool]:
    """Create a lead or merge into the existing one. Safe under concurrency: the unique identity rows decide
    the winner and the loser retries as an update."""
    if data.get("type") not in ("b2b", "b2c"):
        raise Invalid("A lead must be a business or an individual")
    ids = identities_for(data)
    for _ in range(3):
        matches = _match(db, ids)
        if matches:
            lead = matches[0]
            for extra in matches[1:]:
                merge_leads(db, lead, extra)
            _fill(lead, data)
            try:
                with db.begin_nested():
                    _claim(db, lead, ids)
                return lead, False
            except IntegrityError:
                continue
        try:
            with db.begin_nested():
                lead = Lead(org_id=org_of(db), created_at=now(db), updated_at=now(db), **{k: v for k, v in data.items() if k in FIELDS and v is not None})
                lead.name = (lead.name or "").strip()[:200] or "Unnamed enquiry"
                lead.email, lead.phone = norm_email(data.get("email")), norm_phone(data.get("phone"))
                lead.attributes = dict(data.get("attributes") or {})
                db.add(lead)
                db.flush()
                _claim(db, lead, ids)
            return lead, True
        except IntegrityError:
            continue  # someone else created it between our lookup and insert
    raise Invalid("This record is being changed by someone else. Try again.")


def _claim(db: Session, lead: Lead, ids: list[tuple[str, str]]) -> None:
    owned = {(i.kind, i.value) for i in db.scalars(select(LeadIdentity).where(LeadIdentity.lead_id == lead.id))}
    db.add_all(LeadIdentity(org_id=org_of(db), lead_id=lead.id, kind=k, value=v) for k, v in ids if (k, v) not in owned)
    db.flush()


def _fill(lead: Lead, data: dict[str, Any]) -> None:
    """Fill gaps; never overwrite what is already known with a weaker source."""
    clean = {**data, "email": norm_email(data.get("email")), "phone": norm_phone(data.get("phone"))}
    for f in MERGEABLE:
        if clean.get(f) and not getattr(lead, f):
            setattr(lead, f, clean[f])
    lead.attributes = {**(data.get("attributes") or {}), **lead.attributes}
    if data.get("name") and lead.name in ("", "Unnamed enquiry", "Website visitor"):
        lead.name = data["name"]


def merge_leads(db: Session, keep: Lead, drop: Lead) -> None:
    for model in (LeadIdentity, Contact, Evidence, Activity, Consent, Conversation, Message, FollowUp, Appointment):
        db.execute(update(model).where(model.lead_id == drop.id).values(lead_id=keep.id))
    db.execute(update(PropertyAssessment).where(PropertyAssessment.lead_id == drop.id).values(lead_id=keep.id))
    db.execute(update(ReferralLink).where(ReferralLink.referrer_lead_id == drop.id).values(referrer_lead_id=keep.id))
    _fill(keep, {f: getattr(drop, f) for f in (*MERGEABLE, "name", "attributes")})
    if STAGES.index(drop.stage) > STAGES.index(keep.stage) and drop.stage != "lost":
        keep.stage = drop.stage
    order = ("none", "engaged", "stated")
    keep.intent = max(keep.intent, drop.intent, key=order.index)
    keep.tags = sorted({*keep.tags, *drop.tags})
    activity(db, "merged", f"Merged duplicate record {drop.name}", lead_id=keep.id)
    db.flush()
    db.delete(drop)
    db.flush()


def add_evidence(db: Session, lead: Lead, kind: str, claim: str, source: str, *, url: str | None = None, confidence: int = 60,
                 verification: str = "unverified") -> None:
    exists = db.scalar(select(Evidence.id).where(Evidence.lead_id == lead.id, Evidence.claim == claim, Evidence.source == source))
    if not exists:
        db.add(Evidence(org_id=org_of(db), lead_id=lead.id, kind=kind, claim=claim[:600], source=source, source_url=url,
                        confidence=confidence, verification=verification, retrieved_at=now(db)))


def move_stage(db: Session, lead: Lead, stage: str, *, actor: str = "system", forward_only: bool = False, reason: str = "") -> None:
    if stage not in STAGES:
        raise Invalid("Unknown pipeline stage")
    if stage == lead.stage or (forward_only and (lead.stage in ("won", "lost") or STAGES.index(stage) <= STAGES.index(lead.stage))):
        return
    old, lead.stage = lead.stage, stage
    lead.won_at = now(db) if stage == "won" else None
    if stage == "lost":
        lead.lost_reason = reason
    activity(db, "stage", f"Moved from {old} to {stage}", lead_id=lead.id, actor=actor, body=reason)
    if stage in ("won", "lost"):
        from growthos.services.followups import cancel_followups

        cancel_followups(db, lead.id, f"Lead marked {stage}")
    score_lead(db, lead)


# ---------------------------------------------------------------- consent and suppression


def record_consent(db: Session, lead: Lead, channel: str, granted: bool, source: str, wording: str = "", at: datetime | None = None) -> None:
    db.add(Consent(org_id=org_of(db), lead_id=lead.id, channel=channel, status="granted" if granted else "revoked", source=source,
                   wording=wording, at=at or now(db)))
    db.flush()


def has_consent(db: Session, lead_id: uuid.UUID, channel: str) -> bool:
    return db.scalar(select(Consent.status).where(Consent.lead_id == lead_id, Consent.channel == channel)
                     .order_by(Consent.at.desc(), Consent.created_at.desc()).limit(1)) == "granted"


def suppress(db: Session, channel: str, address: str, reason: str) -> None:
    """Suppress an address, stop its follow-ups and withdraw consent. Idempotent."""
    from sqlalchemy.dialects.postgresql import insert

    from growthos.services.followups import cancel_followups

    value = norm_email(address) if channel == "email" else norm_phone(address)
    if not value:
        raise Invalid("Enter a valid address to suppress")
    db.execute(insert(Suppression).values(org_id=org_of(db), channel=channel, value=value, reason=reason, created_at=now(db)).on_conflict_do_nothing())
    kind = "email" if channel == "email" else "phone"
    for lead in _match(db, [(kind, value)]):
        record_consent(db, lead, channel, False, reason)
        cancel_followups(db, lead.id, f"Opted out: {reason}", channel=channel)
        activity(db, "opt_out", f"Opted out of {channel}", lead_id=lead.id, body=reason)
    db.flush()


def is_suppressed(db: Session, channel: str, address: str) -> bool:
    value = norm_email(address) if channel == "email" else norm_phone(address)
    return db.scalar(select(Suppression.id).where(Suppression.channel == channel, Suppression.value == (value or address))) is not None


def capture_lead(db: Session, data: dict[str, Any], *, consent: dict[str, bool], wording: str, requirement: str = "") -> tuple[Lead, bool]:
    """An enquiry the customer submitted themselves, from any channel."""
    if not norm_email(data.get("email")) and not norm_phone(data.get("phone")):
        raise Invalid("Enter a valid phone number or email address")
    lead, new = upsert_lead(db, {"type": "b2c", **data, "intent": "stated"})
    lead.intent = "stated"
    if requirement:
        add_evidence(db, lead, "stated", f"Said: {requirement}", data.get("source", "form"), confidence=95, verification="stated by customer")
    for channel, granted in consent.items():
        if granted:
            record_consent(db, lead, channel, True, data.get("source", "form"), wording)
    activity(db, "enquiry", f"New enquiry from {SOURCES.get(str(data.get('source')), 'your website')}", lead_id=lead.id,
             campaign_id=data.get("campaign_id"), body=requirement, actor="customer")
    score_lead(db, lead)
    if lead.stage == "discovered" and lead.score >= 50:
        move_stage(db, lead, "qualified", forward_only=True)
    return lead, new
