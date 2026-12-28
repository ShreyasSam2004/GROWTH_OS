"""Scheduled follow-ups. Stop conditions are checked when they happen and again just before sending."""
import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from growthos.core.db import now, org_of
from growthos.core.errors import DomainError, ProviderError
from growthos.models import Appointment, Campaign, Conversation, FollowUp, Lead, Message
from growthos.services.common import activity

BATCH = 100


def schedule(db: Session, *, lead_id: uuid.UUID, channel: str, step: int, due_at: datetime, body: str, subject: str = "",
             conversation_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None) -> None:
    from sqlalchemy.dialects.postgresql import insert

    db.execute(insert(FollowUp).values(
        org_id=org_of(db), lead_id=lead_id, channel=channel, step=step, due_at=due_at, body=body, subject=subject,
        conversation_id=conversation_id, campaign_id=campaign_id, created_at=now(db),
        idempotency_key=f"{campaign_id or conversation_id or 'direct'}:{lead_id}:{channel}:{step}").on_conflict_do_nothing())


def cancel_followups(db: Session, lead_id: uuid.UUID | None, reason: str, *, channel: str | None = None,
                     campaign_id: uuid.UUID | None = None) -> int:
    q = update(FollowUp).where(FollowUp.status == "scheduled").values(status="cancelled", reason=reason)
    if lead_id:
        q = q.where(FollowUp.lead_id == lead_id)
    if channel:
        q = q.where(FollowUp.channel == channel)
    if campaign_id:
        q = q.where(FollowUp.campaign_id == campaign_id)
    n = db.execute(q).rowcount  # type: ignore[attr-defined]
    if n and lead_id:
        activity(db, "follow_up", f"Stopped {n} scheduled follow-up{'s' if n > 1 else ''}", lead_id=lead_id, body=reason)
    return n


def stop_reason(db: Session, f: FollowUp) -> str | None:
    lead = db.get(Lead, f.lead_id)
    if lead is None or lead.stage in ("won", "lost"):
        return "Lead is closed"
    if db.scalar(select(Appointment.id).where(Appointment.lead_id == f.lead_id, Appointment.status == "booked").limit(1)):
        return "Appointment booked"
    replied = db.scalar(select(Message.id).where(Message.lead_id == f.lead_id, Message.direction == "in", Message.at > f.created_at,
                                                 Message.meta["auto_reply"].astext.is_distinct_from("true")).limit(1))
    if replied:
        return "Customer replied"
    if f.campaign_id:
        status = db.scalar(select(Campaign.status).where(Campaign.id == f.campaign_id))
        if status in ("cancelled", "failed"):
            return "Campaign cancelled"
    if f.conversation_id and db.scalar(select(Conversation.status).where(Conversation.id == f.conversation_id)) == "human":
        return "A person has taken over"
    return None


def process_due(db: Session) -> dict[str, int]:
    """Send what is due. SKIP LOCKED lets several workers share the queue without double-sending."""
    from growthos.services.common import ensure_not_paused
    from growthos.services.messaging import deliver, queue_message

    counts = {"sent": 0, "cancelled": 0, "failed": 0}
    try:
        ensure_not_paused(db)
    except DomainError:
        return counts
    due = list(db.scalars(select(FollowUp).where(FollowUp.status == "scheduled", FollowUp.due_at <= now(db))
                          .order_by(FollowUp.due_at).limit(BATCH).with_for_update(skip_locked=True)))
    for f in due:
        if f.campaign_id and db.scalar(select(Campaign.status).where(Campaign.id == f.campaign_id)) == "paused":
            continue
        if reason := stop_reason(db, f):
            f.status, f.reason = "cancelled", reason
            counts["cancelled"] += 1
            continue
        lead = db.get(Lead, f.lead_id)
        assert lead is not None
        try:
            msg = queue_message(db, lead=lead, channel=f.channel, body=f.body, subject=f.subject, key=f"followup:{f.id}",
                                campaign_id=f.campaign_id, conversation_id=f.conversation_id)
            deliver(db, msg)
            if msg.status == "queued":
                continue  # daily cap reached or paused: try again on a later sweep
            f.status, f.reason = ("sent", "") if msg.status in ("sent", "delivered") else ("cancelled" if msg.status == "skipped" else "failed", msg.error)
        except ProviderError as e:
            f.status, f.reason = "failed", e.message
        except DomainError as e:
            f.status, f.reason = "cancelled", e.message
        counts["sent" if f.status == "sent" else "cancelled" if f.status == "cancelled" else "failed"] += 1
    db.flush()
    return counts
