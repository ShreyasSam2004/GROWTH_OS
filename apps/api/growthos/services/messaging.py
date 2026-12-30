"""Outbound messages: who may be contacted, at-most-once delivery, and inbound email handling."""
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from growthos.adapters.registry import credentials, get_adapter, org_mode
from growthos.adapters.types import OutboundEmail
from growthos.config import get_settings
from growthos.core.db import now, org_of
from growthos.core.errors import ApprovalRequired, DomainError, Invalid, ProviderError, Suppressed
from growthos.core.security import make_token
from growthos.models import Conversation, Lead, Message, Organization
from growthos.services.common import activity, charge, ensure_not_paused, get_org, norm_email, norm_phone
from growthos.services.followups import cancel_followups
from growthos.services.leads import has_consent, is_suppressed, move_stage, suppress

WHATSAPP_WINDOW = timedelta(hours=24)


def get_conversation(db: Session, *, channel: str, external_id: str, lead_id: uuid.UUID | None = None, subject: str = "",
                     campaign_id: uuid.UUID | None = None, language: str = "en") -> Conversation:
    q = select(Conversation).where(Conversation.channel == channel, Conversation.external_id == external_id)
    conv = db.scalar(q)
    if conv is None:
        db.execute(insert(Conversation).values(org_id=org_of(db), channel=channel, external_id=external_id, lead_id=lead_id, subject=subject,
                                               campaign_id=campaign_id, language=language, last_message_at=now(db), status="ai")
                   .on_conflict_do_nothing())
        conv = db.scalar(q)
        assert conv is not None
    if lead_id and conv.lead_id is None:
        conv.lead_id = lead_id
    return conv


def check_contact_allowed(db: Session, lead: Lead, channel: str, address: str) -> None:
    """The one gate for every outbound message, whoever or whatever asked for it."""
    if not address:
        raise Invalid(f"No {channel} address on file")
    if is_suppressed(db, channel, address):
        raise Suppressed("This person opted out")
    if channel == "email":
        if lead.email_status == "invalid" and norm_email(address) == lead.email:
            raise Invalid("This email address is known to be invalid")
        talking = db.scalar(select(Message.id).where(Message.lead_id == lead.id, Message.channel == "email", Message.direction == "in").limit(1))
        if lead.type == "b2c" and not talking and not has_consent(db, lead.id, "email"):
            raise ApprovalRequired("Individuals can only be emailed after they opt in")
    if channel == "whatsapp" and not has_consent(db, lead.id, "whatsapp") and not _window_open(db, lead):
        raise ApprovalRequired("WhatsApp messages need the customer's opt-in")


def _window_open(db: Session, lead: Lead) -> bool:
    last = db.scalar(select(func.max(Conversation.last_inbound_at)).where(Conversation.lead_id == lead.id, Conversation.channel == "whatsapp"))
    return bool(last and now(db) - last < WHATSAPP_WINDOW)


def queue_message(db: Session, *, lead: Lead, channel: str, body: str, key: str, subject: str = "", campaign_id: uuid.UUID | None = None,
                  conversation_id: uuid.UUID | None = None, sender: str = "ai", to: str = "", status: str = "queued") -> Message:
    """Create the message once. The same key always returns the same row."""
    to = to or (lead.email if channel == "email" else lead.phone) or ""
    db.execute(insert(Message).values(
        org_id=org_of(db), lead_id=lead.id, campaign_id=campaign_id, conversation_id=conversation_id, direction="out", channel=channel,
        sender=sender, to_address=to, subject=subject, body=body, status=status, idempotency_key=key, at=now(db),
        simulated=org_mode(db) == "demo").on_conflict_do_nothing())
    msg = db.scalar(select(Message).where(Message.idempotency_key == key))
    assert msg is not None
    return msg


def _sent_today(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Message).where(
        Message.channel == "email", Message.direction == "out", Message.campaign_id.is_not(None),
        Message.status.in_(("sending", "sent", "delivered")), Message.at >= now(db) - timedelta(days=1))) or 0


def deliver(db: Session, msg: Message) -> Message:
    """Send one queued message at most once.

    The claim is committed before the provider is called. If the process dies in between, the message stays
    `sending` and is later marked failed instead of being resent, because a duplicate is worse than a gap.
    """
    lead = db.get(Lead, msg.lead_id) if msg.lead_id else None
    if lead is None:
        raise Invalid("This message has no recipient")
    try:
        if msg.sender != "human":
            ensure_not_paused(db)
        check_contact_allowed(db, lead, msg.channel, msg.to_address)
        cap = int(get_org(db).settings.get("email_daily_cap", 40))
        if msg.channel == "email" and msg.campaign_id and _sent_today(db) >= cap:
            return msg  # stays queued; the hourly sweep continues tomorrow
        adapter: Any = get_adapter(db, msg.channel) if msg.channel != "web" else None
    except DomainError as e:
        if e.code == "automation_paused":
            return msg
        msg.status, msg.error = "skipped", e.message
        db.flush()
        return msg

    claimed = db.execute(update(Message).where(Message.id == msg.id, Message.status == "queued").values(status="sending", at=now(db))
                         .returning(Message.id)).scalar()
    if claimed is None:
        db.refresh(msg)
        return msg
    if msg.conversation_id is None:
        conv = get_conversation(db, channel=msg.channel, external_id=msg.to_address, lead_id=lead.id, subject=msg.subject, campaign_id=msg.campaign_id)
        msg.conversation_id = conv.id
    db.commit()

    status, error, ref = "sent", "", None
    try:
        if msg.channel == "email":
            ref = adapter.send(_email(db, msg, lead))
        elif msg.channel == "whatsapp":
            charge(db, "whatsapp", "message", _unit("whatsapp"), simulated=adapter.simulated)
            ref = _send_whatsapp(db, adapter, msg, lead)
        else:
            ref = f"web-{msg.id}"
    except ProviderError as e:
        status = "bounced" if e.details.get("bounced") else "failed"
        error = e.message + (" It may still have been delivered, so it was not retried." if e.details.get("outcome_unknown") else "")
    except DomainError as e:
        status, error = "failed", e.message
    msg.status, msg.error, msg.provider_message_id = status, error, ref
    if thread := db.get(Conversation, msg.conversation_id):
        thread.last_message_at = now(db)
    if status == "sent":
        if msg.campaign_id and lead.campaign_id is None and lead.intent == "none":
            lead.campaign_id = msg.campaign_id  # first touch
        activity(db, "message_sent", f"{'Email' if msg.channel == 'email' else 'Message'} sent" + (f": {msg.subject}" if msg.subject else ""),
                 lead_id=lead.id, campaign_id=msg.campaign_id, actor=msg.sender)
        if msg.campaign_id or msg.sender == "human":
            move_stage(db, lead, "contacted", forward_only=True)
    elif status == "bounced":
        _bounced(db, msg, lead)
    db.commit()
    if status == "sent" and org_mode(db) == "demo":
        from growthos.services.simulator import after_send

        after_send(db, msg)
        db.commit()
    return msg


def _unit(provider: str) -> Any:
    from growthos.adapters.registry import PROVIDERS

    return PROVIDERS[provider].unit_cost


def _email(db: Session, msg: Message, lead: Lead) -> OutboundEmail:
    org = get_org(db)
    creds = {} if org.mode == "demo" else (credentials(db, "email") or {})
    unsub = f"{get_settings().public_web_url}/u/{make_token('unsub', msg.id.hex)}"
    domain = _domain(org, creds)
    footer = _footer(org, creds, unsub) if msg.campaign_id else ""
    last_in = db.scalar(select(Message.provider_message_id).where(Message.conversation_id == msg.conversation_id, Message.direction == "in")
                        .order_by(Message.at.desc()).limit(1))
    return OutboundEmail(to=msg.to_address, subject=msg.subject or f"Message from {org.name}", body=msg.body + footer,
                         message_id=f"<{msg.id.hex}@{domain}>", unsubscribe_url=unsub, in_reply_to=last_in)


def _domain(org: Organization, creds: dict[str, Any]) -> str:
    return str(creds.get("from_email") or f"mail@{org.slug}.example.com").split("@")[-1]


def _footer(org: Organization, creds: dict[str, Any], unsub: str) -> str:
    postal = creds.get("postal_address") or org.settings.get("postal_address", "")
    return f"\n\n--\n{org.name}{', ' + postal if postal else ''}\nNot relevant? Unsubscribe: {unsub}"


def send_test(db: Session, campaign_id: uuid.UUID, to: str) -> bool:
    """Send the owner one of the emails as its reader will see it. Returns whether anything really left."""
    msg = db.scalar(select(Message).where(Message.campaign_id == campaign_id, Message.direction == "out", Message.channel == "email").order_by(Message.at, Message.to_address).limit(1))
    if msg is None:
        raise Invalid("There is no email to test")
    org, adapter = get_org(db), get_adapter(db, "email")
    creds = {} if org.mode == "demo" else (credentials(db, "email") or {})
    adapter.send(OutboundEmail(to=to, subject=f"[Test] {msg.subject}", body=msg.body + _footer(org, creds, "(each person gets their own link here)"),
                               message_id=f"<test-{uuid.uuid4().hex}@{_domain(org, creds)}>", unsubscribe_url=get_settings().public_web_url, in_reply_to=None))
    return not adapter.simulated


def _send_whatsapp(db: Session, adapter: Any, msg: Message, lead: Lead) -> str:
    to = (norm_phone(msg.to_address) or "").lstrip("+")
    if _window_open(db, lead):
        return adapter.send_text(to, msg.body)
    template = "follow_up" if adapter.simulated else adapter.c.get("follow_up_template")
    if not template:
        raise Invalid("The 24-hour reply window has closed and no approved WhatsApp template is set in Integrations")
    msg.meta = {**msg.meta, "template": template}
    return adapter.send_template(to, template, lead.language, [lead.name.split()[0]])


def _bounced(db: Session, msg: Message, lead: Lead) -> None:
    if lead.email == norm_email(msg.to_address):
        lead.email_status = "invalid"
    cancel_followups(db, lead.id, "Email bounced", channel="email")
    suppress(db, "email", msg.to_address, "bounced")
    activity(db, "bounce", "Email bounced", lead_id=lead.id, campaign_id=msg.campaign_id, body=msg.error)


STOP_WORDS = ("unsubscribe", "stop", "remove me", "opt out", "do not contact", "நிறுத்து", "நிறுத்தவும்")


def is_opt_out(text: str) -> bool:
    t = " ".join(text.lower().split()).strip(" .!")
    return t in STOP_WORDS or any(w in t for w in ("unsubscribe", "remove me", "do not contact", "stop messaging", "stop emailing"))


def receive_email(db: Session, *, refs: list[str], from_addr: str, text: str, external_id: str, bounce: bool = False, auto: bool = False) -> str:
    """Apply one inbound email to the thread it answers. Returns what happened."""
    original = None
    for ref in refs:
        original = db.scalar(select(Message).where(Message.provider_message_id == ref, Message.direction == "out"))
        if original:
            break
    if original is None or original.lead_id is None:
        return "unmatched"
    if db.scalar(select(Message.id).where(Message.idempotency_key == f"in:{external_id}")):
        return "duplicate"
    lead = db.get(Lead, original.lead_id)
    assert lead is not None
    if bounce:
        if original.status != "bounced":
            original.status, original.error = "bounced", "The recipient's server returned the message"
            _bounced(db, original, lead)
        return "bounce"
    conv = db.get(Conversation, original.conversation_id)
    assert conv is not None
    db.add(Message(org_id=org_of(db), conversation_id=conv.id, lead_id=lead.id, campaign_id=original.campaign_id, direction="in", channel="email",
                   sender="customer", subject=f"Re: {original.subject}", body=text[:5000], status="received", provider_message_id=external_id,
                   idempotency_key=f"in:{external_id}", at=now(db), simulated=org_mode(db) == "demo", meta={"auto_reply": auto}))
    conv.last_message_at = conv.last_inbound_at = now(db)
    if auto:
        return "auto_reply"
    conv.unread += 1
    if is_opt_out(text):
        suppress(db, "email", original.to_address, "asked to stop by email")
        return "opt_out"
    cancel_followups(db, lead.id, "Customer replied")
    if lead.intent == "none":
        lead.intent = "engaged"
    activity(db, "reply", "Replied to your email", lead_id=lead.id, campaign_id=original.campaign_id, body=text[:400], actor="customer")
    db.flush()
    return "reply"
