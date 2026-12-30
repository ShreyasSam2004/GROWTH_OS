"""Email marketing: one request in, one campaign out, then its results, repeats and ideas."""
import uuid
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growthos.adapters.registry import credentials, is_connected, org_mode
from growthos.agent import orchestrator
from growthos.core.db import now
from growthos.core.errors import Forbidden, Invalid
from growthos.core.ratelimit import hit
from growthos.models import (
    AgentEvent,
    AgentRun,
    AgentSchedule,
    Approval,
    Campaign,
    Conversation,
    Lead,
    Message,
)
from growthos.routers.deps import Db, Me, Principal, dump, need
from growthos.services import campaigns as camp
from growthos.services import email_marketing as em
from growthos.services.common import audit, get_or_404, get_org
from growthos.services.messaging import send_test
from growthos.worker.jobs import enqueue

router = APIRouter(tags=["Email marketing"])
Marketer = Annotated[Principal, Depends(need("campaigns"))]
WORKING = ("queued", "running")


@router.get("/email")
def overview(db: Db, _: Me) -> dict[str, Any]:
    org, k = get_org(db), em.known(db)
    creds = credentials(db, "email") if org_mode(db) != "demo" else None
    return {
        "connected": is_connected(db, "email"), "from_email": (creds or {}).get("from_email", ""), "paused": org.automation_paused, "daily_cap": int(org.settings.get("email_daily_cap", 40)), "sent_today": em.sent_today(db),
        "run": _run(db), "waiting": _waiting(db), "campaigns": em.results(db), "ideas": em.ideas(db, k),
        "repeats": [_repeat(db, s) for s in db.scalars(select(AgentSchedule).where(AgentSchedule.kind == "email").order_by(AgentSchedule.created_at))],
        "unread": db.scalar(select(func.count()).select_from(Conversation).where(Conversation.channel == "email", Conversation.unread > 0)) or 0, "people": _people(db, k)}


def _run(db: Session) -> dict[str, Any] | None:
    """The request being worked on, or the one that has just ended, so that its outcome can be shown."""
    run = db.scalar(select(AgentRun).where(AgentRun.kind == "email").order_by(AgentRun.created_at.desc()).limit(1))
    if run is None or (run.status not in WORKING and (run.finished_at is None or run.finished_at < now(db) - timedelta(minutes=30))):
        return None
    events = list(db.scalars(select(AgentEvent).where(AgentEvent.run_id == run.id, AgentEvent.type.in_(("tool_start", "progress"))).order_by(AgentEvent.seq.desc()).limit(8)))
    return dump(run, "id", "objective", "status", "summary", "error", working=run.status in WORKING, repeated=run.schedule_id is not None, steps=[dump(e, "seq", "type", "title", "detail") for e in reversed(events)])


def _waiting(db: Session) -> list[dict[str, Any]]:
    """Campaigns the owner has to look at, whoever drafted them."""
    out = []
    for c in db.scalars(select(Campaign).where(Campaign.channel == "email", Campaign.status.in_(("draft", "pending_approval", "failed"))).order_by(Campaign.created_at.desc()).limit(20)):
        a = db.scalar(select(Approval).where(Approval.subject_id == c.id, Approval.status == "pending").order_by(Approval.created_at.desc()).limit(1))
        people = db.execute(select(Message, Lead).join(Lead, Lead.id == Message.lead_id).where(Message.campaign_id == c.id, Message.status == "draft").order_by(Lead.name, Message.id)).tuples().all()
        run = db.get(AgentRun, c.run_id) if c.run_id else None
        if not people:
            continue
        out.append(dump(c, "id", "name", "status", "content", "last_error", "simulated", request=c.rationale, who=c.audience.get("who", ""), send_at=c.audience.get("send_at") or None, same_words=bool(c.audience.get("same_words")),
                        own_words=bool(c.audience.get("own_words")), left_out=c.audience.get("left_out", []), every_days=c.audience.get("every_days", 0), repeating=bool(run and run.schedule_id), can_repeat=bool(run and run.kind == "email" and not run.schedule_id),
                        note=run.summary if run and run.kind == "email" else "", approval=dump(a, "id", "summary") if a else None, messages=[dump(m, "id", "lead_id", "to_address", "subject", "body", lead=x.name, follow_ups=[camp.fill(f["body"], x) for f in c.content.get("follow_ups") or []]) for m, x in people]))
    return out


def _repeat(db: Session, s: AgentSchedule) -> dict[str, Any]:
    last = db.scalar(select(AgentRun).where(AgentRun.schedule_id == s.id).order_by(AgentRun.created_at.desc()).limit(1))
    return dump(s, "id", "every_days", "enabled", "auto_send", "max_emails", "next_run_at", request=s.objective, last=dump(last, "status", "summary", "error", "finished_at") if last else None)


def _people(db: Session, k: em.Known) -> dict[str, int]:
    """How much of the customer list can be emailed at all."""
    leads = list(db.scalars(select(Lead).where(Lead.stage != "lost")))
    reasons = [em.why_not(x, k) for x in leads]
    return {"can_email": sum(r not in ("No email address", "Opted out or their address does not work", "Have not agreed to emails", "Address could not be checked") for r in reasons),
            "no_address": reasons.count("No email address"), "not_agreed": reasons.count("Have not agreed to emails"), "opted_out": reasons.count("Opted out or their address does not work")}


class RequestIn(BaseModel):
    request: str = Field(min_length=5, max_length=4000)


@router.post("/email/requests")
def ask(body: RequestIn, db: Db, p: Marketer) -> dict[str, Any]:
    """Start preparing one email campaign from the owner's own instruction. Nothing is sent without approval."""
    hit(f"email:{p.org_id}", 30, 3600)
    run = orchestrator.create_run(db, body.request, user_id=p.user_id, kind="email")
    audit(db, p.name, "email.requested", run, request=body.request[:200])
    enqueue(db, "run_agent", run.id)
    return {"id": run.id}


@router.post("/email/campaigns/{cid}/test")
def test_email(cid: uuid.UUID, db: Db, p: Marketer) -> dict[str, Any]:
    """Send one of the emails to the person asking, and to nobody else."""
    hit(f"email-test:{p.org_id}", 20, 3600)
    c = get_or_404(db, Campaign, cid, "Campaign")
    if c.channel != "email":
        raise Invalid("Only emails can be tested")
    really = send_test(db, cid, p.email)
    audit(db, p.name, "email.tested", c)
    return {"to": p.email, "sent": really}


class RepeatIn(BaseModel):
    request: str = Field(min_length=5, max_length=4000)
    every_days: int = Field(ge=1, le=90)
    auto: bool = False
    max_emails: int = Field(default=20, ge=1, le=100)
    campaign_id: uuid.UUID | None = None  # the first one, already prepared


@router.post("/email/repeats")
def add_repeat(body: RepeatIn, db: Db, p: Marketer) -> dict[str, Any]:
    if body.auto and not p.can("approve"):
        raise Forbidden("Only an owner or admin can let emails go out without asking")
    c = get_or_404(db, Campaign, body.campaign_id, "Campaign") if body.campaign_id else None
    s = em.add_repeat(db, request=body.request, every_days=body.every_days, auto=body.auto, max_emails=body.max_emails, user_id=p.user_id, actor=p.name, campaign=c)
    return {"id": s.id}


class RepeatEdit(BaseModel):
    enabled: bool


def _saved(db: Session, sid: uuid.UUID) -> AgentSchedule:
    s: AgentSchedule = get_or_404(db, AgentSchedule, sid, "Repeating email")
    if s.kind != "email":
        raise Invalid("That is not a repeating email")
    return s


@router.patch("/email/repeats/{sid}")
def edit_repeat(sid: uuid.UUID, body: RepeatEdit, db: Db, p: Marketer) -> dict[str, bool]:
    s = _saved(db, sid)
    if body.enabled and s.auto_send and not p.can("approve"):
        raise Forbidden("Only an owner or admin can let emails go out without asking")
    if body.enabled and not s.enabled:
        s.next_run_at = max(s.next_run_at, now(db))
    s.enabled = body.enabled
    audit(db, p.name, "email.repeat_changed", s, enabled=body.enabled)
    return {"ok": True}


@router.delete("/email/repeats/{sid}")
def remove_repeat(sid: uuid.UUID, db: Db, p: Marketer) -> dict[str, bool]:
    s = _saved(db, sid)
    audit(db, p.name, "email.repeat_removed", s)
    db.delete(s)
    return {"ok": True}
