"""Inbound email replies, Meta leads and mailbox polling."""
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.adapters.registry import get_adapter
from growthos.core.db import now, org_of
from growthos.models import Ad, Campaign, Conversation, Lead, Message
from growthos.services import appointments
from growthos.services.common import get_org
from growthos.services.leads import capture_lead, move_stage
from growthos.services.messaging import receive_email
from growthos.services.scoring import score_lead

POSITIVE = ("visit", "call", "interested", "pricing", "price", "quote", "proposal", "meet", "details", "send", "yes", "discuss", "references")
NEGATIVE = ("not interested", "no thanks", "not a priority", "not looking", "already have")


def suggest_email_reply(db: Session, conversation_id: uuid.UUID) -> Message | None:
    """Classify the latest email reply and draft an answer. Drafts are never sent without a person."""
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.lead_id is None:
        return None
    last = db.scalar(select(Message).where(Message.conversation_id == conv.id, Message.direction == "in").order_by(Message.at.desc(), Message.created_at.desc()).limit(1))
    lead = db.get(Lead, conv.lead_id)
    if last is None or lead is None or last.meta.get("auto_reply"):
        return None
    text = last.body.lower()
    org = get_org(db)
    name = next((c.name.split()[0] for c in lead.contacts if c.name), "there")
    if any(w in text for w in NEGATIVE):
        body = f"Hi {name},\n\nThank you for letting me know. I will leave it there. If things change, you can reply to this email at any time.\n\nRegards,\n{org.name}"
    elif any(w in text for w in POSITIVE):
        lead.intent = "stated"
        move_stage(db, lead, "interested", forward_only=True)
        slots = appointments.available_slots(db, days=7, limit=40)
        options = list({s["start"][:10]: s["label"] for s in slots}.values())[:3]
        lines = "\n".join(f"- {o}" for o in options)
        body = (f"Hi {name},\n\nThank you for getting back to me. We can visit at one of these times:\n{lines}\n\n"
                f"Reply with the one that suits you. We will look at the site and then share a written proposal with pricing.\n\nRegards,\n{org.name}")
    else:
        body = f"Hi {name},\n\nThank you for your reply. Could you tell me a little more about what you need, so I can point you to the right person?\n\nRegards,\n{org.name}"
    score_lead(db, lead)
    draft = Message(org_id=org_of(db), conversation_id=conv.id, lead_id=lead.id, direction="out", channel="email", sender="ai", to_address=lead.email or conv.external_id,
                    subject=conv.subject and f"Re: {conv.subject}", body=body, status="draft", idempotency_key=f"suggest:{last.id}", at=now(db), simulated=last.simulated)
    db.add(draft)
    db.flush()
    return draft


def poll_mailbox(db: Session) -> dict[str, int]:
    """Read new replies from the connected mailbox. Demo organisations get theirs from the simulator."""
    counts: dict[str, int] = {}
    box = get_adapter(db, "email")
    if box.simulated:
        return counts
    for mail in box.fetch_replies((now(db) - timedelta(days=3)).date()):
        if not mail["refs"] or not mail["id"]:
            continue
        outcome = receive_email(db, refs=mail["refs"], from_addr=mail["from"], text=mail["text"], external_id=mail["id"], bounce=mail["bounce"], auto=mail["auto"])
        counts[outcome] = counts.get(outcome, 0) + 1
        if outcome == "reply" and (m := db.scalar(select(Message).where(Message.idempotency_key == f"in:{mail['id']}"))) and m.conversation_id:
            suggest_email_reply(db, m.conversation_id)
    return counts


def ingest_meta_lead(db: Session, leadgen_id: str) -> Lead:
    """Fetch a submitted lead form by id. The webhook itself carries no personal data."""
    data = get_adapter(db, "meta_ads").lead(leadgen_id)
    f: dict[str, Any] = data["fields"]
    campaign_id = db.scalar(select(Campaign.id).where(Campaign.provider_ref == data["campaign_id"])) if data.get("campaign_id") else None
    ad = db.scalar(select(Ad).where(Ad.provider_ref == str(data["ad_id"]))) if data.get("ad_id") else None
    campaign_id = campaign_id or (ad.campaign_id if ad else None)
    extra = {k: v for k, v in f.items() if k not in ("full_name", "phone_number", "email", "city")}
    lead, _ = capture_lead(db, {"type": "b2c", "name": f.get("full_name") or "Unnamed enquiry", "phone": f.get("phone_number"), "email": f.get("email"),
                                "city": f.get("city", ""), "campaign_id": campaign_id, "ad_id": ad.id if ad else None, "source": "meta_lead_form", "attributes": extra},
                           consent={"phone": bool(f.get("phone_number")), "email": bool(f.get("email"))}, wording="Submitted a Meta lead form",
                           requirement="; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in extra.items()))
    return lead
