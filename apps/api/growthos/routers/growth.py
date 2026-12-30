"""The agent, approvals, campaigns, recommendations and measurement."""
import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growthos.agent import orchestrator
from growthos.core.db import now, org_of, tenant_session, utcnow
from growthos.core.errors import Conflict, Invalid
from growthos.core.ratelimit import hit
from growthos.models import (
    Activity,
    AdChange,
    AgentEvent,
    AgentRun,
    AgentSchedule,
    Appointment,
    Approval,
    Campaign,
    Conversation,
    Experiment,
    LandingPage,
    Lead,
    MarketArea,
    Message,
    MetricDaily,
    PropertyAssessment,
    Recommendation,
    ReferralLink,
    ToolCall,
)
from growthos.routers.deps import Db, Me, Principal, dump, need, principal
from growthos.routers.social import show
from growthos.services import campaigns as camp
from growthos.services import email_marketing, meta_ads, optimiser, social
from growthos.services.analytics import report
from growthos.services.common import api_spend, audit, budget_month, get_or_404, get_org
from growthos.services.content import CONTENT_MODELS, validate_content
from growthos.worker.jobs import enqueue

router = APIRouter(tags=["Growth"])
Operator = Annotated[Principal, Depends(need("agent"))]
Marketer = Annotated[Principal, Depends(need("campaigns"))]
Approver = Annotated[Principal, Depends(need("approve"))]

RUN = ("id", "objective", "status", "provider", "plan", "strategy", "summary", "outcome", "error", "iterations", "max_iterations", "cost", "cost_limit", "tokens_in", "tokens_out",
       "cancel_requested", "created_at", "started_at", "finished_at")
CAMPAIGN = ("id", "name", "channel", "segment", "status", "rationale", "audience", "budget_total", "daily_budget", "landing_page_id", "experiment_id", "variant", "provider_ref",
            "provider_confirmed_at", "simulated", "last_error", "run_id", "started_at", "ended_at", "created_at")


# ---------------------------------------------------------------- overview


def money_state(db: Session) -> dict[str, Any]:
    m = budget_month(db)
    return {"limit": m.marketing_limit, "committed": camp.committed(db), "spent": camp.spent(db), "api_limit": m.api_limit, "api_spent": api_spend(db)}


@router.get("/overview")
def overview(db: Db, _: Me) -> dict[str, Any]:
    t = now(db)
    r = report(db, 30)
    pending = list(db.scalars(select(Approval).where(Approval.status == "pending").order_by(Approval.created_at)))
    run = db.scalar(select(AgentRun).where(AgentRun.kind == "growth").order_by(AgentRun.created_at.desc()).limit(1))
    upcoming = db.execute(select(Appointment, Lead.name, Lead.locality).join(Lead, Lead.id == Appointment.lead_id).where(
        Appointment.status == "booked", Appointment.starts_at >= t).order_by(Appointment.starts_at).limit(5)).all()
    recent = db.execute(select(Activity, Lead.name).outerjoin(Lead, Lead.id == Activity.lead_id).where(Activity.type.in_(("enquiry", "reply", "appointment", "stage", "campaign", "opt_out", "error"))).order_by(Activity.at.desc()).limit(8))
    return {
        "totals": r["totals"], "daily": r["daily"], "funnel": r["funnel"], "budget": money_state(db),
        "approvals": [dump(a, "id", "title", "summary", "amount", "kind") for a in pending], "run": dump(run, *RUN) if run else None,
        "recommendations": [_rec(x) for x in db.scalars(select(Recommendation).where(Recommendation.status == "open").order_by(Recommendation.created_at.desc()).limit(3))],
        "appointments": [dump(a, "id", "starts_at", "kind", "lead_id", lead=n, locality=loc) for a, n, loc in upcoming],
        "activity": [dump(a, "id", "type", "title", "lead_id", "campaign_id", "actor", "at", lead=name) for a, name in recent],
        "waiting": db.scalar(select(func.count()).select_from(Conversation).where(Conversation.unread > 0)) or 0}


@router.get("/counts")
def counts(db: Db, _: Me) -> dict[str, int]:
    """Badges for the navigation."""
    return {"approvals": db.scalar(select(func.count()).select_from(Approval).where(Approval.status == "pending")) or 0,
            "conversations": db.scalar(select(func.count()).select_from(Conversation).where(Conversation.unread > 0)) or 0}


# ---------------------------------------------------------------- agent


class Objective(BaseModel):
    objective: str = Field(min_length=10, max_length=2000)


@router.get("/runs")
def runs(db: Db, _: Me) -> list[dict[str, Any]]:
    return [dump(r, "id", "objective", "status", "outcome", "cost", "created_at", "finished_at") for r in db.scalars(select(AgentRun).where(AgentRun.kind == "growth").order_by(AgentRun.created_at.desc()).limit(30))]


@router.post("/runs")
def start_run(body: Objective, db: Db, p: Operator) -> dict[str, Any]:
    hit(f"run:{p.org_id}", 20, 3600)
    if get_org(db).onboarded_at is None:
        raise Invalid("Finish setting up your business first, so the agent knows what you sell")
    run = orchestrator.create_run(db, body.objective, user_id=p.user_id)
    audit(db, p.name, "agent.started", run, objective=body.objective[:200])
    enqueue(db, "run_agent", run.id)
    return {"id": run.id}


@router.get("/runs/{run_id}")
def read_run(run_id: uuid.UUID, db: Db, _: Me) -> dict[str, Any]:
    run = get_or_404(db, AgentRun, run_id, "Run")
    events = db.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.seq))
    tools = db.scalars(select(ToolCall).where(ToolCall.run_id == run_id).order_by(ToolCall.created_at))
    found = db.scalars(select(Lead).where(Lead.run_id == run_id).order_by(Lead.score.desc()).limit(6))
    return dump(run, *RUN, events=[_event(e) for e in events], tools=[dump(t, "id", "name", "status", "attempts", "duration_ms", "cost", "created_at") for t in tools],
                approvals=[_approval(a) for a in db.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status != "superseded").order_by(Approval.created_at))],
                opportunities=[dump(x, "id", "name", "category", "locality", "score", "confidence", "stage", explanation=x.score_detail.get("explanation", "")) for x in found],
                recommendations=[_rec(x) for x in db.scalars(select(Recommendation).where(Recommendation.run_id == run_id))])


def _event(e: AgentEvent) -> dict[str, Any]:
    return dump(e, "seq", "type", "title", "detail", "data", "created_at")


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: uuid.UUID, db: Db, p: Operator) -> dict[str, bool]:
    run = db.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
    if run is None or run.status not in ("queued", "running"):
        raise Conflict("This run is not in progress")
    run.cancel_requested = True
    if run.status == "queued":
        run.status, run.finished_at = "cancelled", now(db)
        orchestrator.emit(db, run.id, "cancelled", "Stopped", "You stopped this run before it began")
    audit(db, p.name, "agent.cancelled", run)
    return {"ok": True}


@router.get("/runs/{run_id}/events")
async def stream(run_id: uuid.UUID, request: Request, p: Annotated[Principal, Depends(principal)], after: int = 0) -> StreamingResponse:
    """Server-sent events. Browsers reconnect with Last-Event-ID, so nothing is missed."""
    last = request.headers.get("last-event-id", "")
    cursor = max(after, int(last) if last.isdigit() else 0)

    def poll(seq: int) -> tuple[list[dict[str, Any]], bool]:
        with tenant_session(p.org_id) as db:
            status = db.scalar(select(AgentRun.status).where(AgentRun.id == run_id))
            rows = [_event(e) for e in db.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id, AgentEvent.seq > seq).order_by(AgentEvent.seq).limit(200))]
            return rows, status is None or (status not in ("queued", "running") and not rows)

    async def body() -> AsyncIterator[str]:
        nonlocal cursor
        yield "retry: 2000\n\n"
        for tick in range(2400):  # about half an hour; the browser then reconnects
            if await request.is_disconnected():
                return
            rows, finished = await run_in_threadpool(poll, cursor)
            for e in rows:
                cursor = e["seq"]
                yield f"id: {cursor}\ndata: {json.dumps(jsonable_encoder(e), ensure_ascii=False)}\n\n"
            if finished:
                yield "event: done\ndata: {}\n\n"
                return
            if tick % 20 == 19:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.7)

    return StreamingResponse(body(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


class ScheduleIn(Objective):
    every_days: int = Field(default=7, ge=1, le=90)
    enabled: bool = True


@router.get("/schedules")
def schedules(db: Db, _: Me) -> list[dict[str, Any]]:
    return [dump(s, "id", "objective", "every_days", "enabled", "next_run_at") for s in db.scalars(select(AgentSchedule).where(AgentSchedule.kind == "growth").order_by(AgentSchedule.created_at))]


@router.post("/schedules")
def add_schedule(body: ScheduleIn, db: Db, p: Operator) -> dict[str, Any]:
    if (db.scalar(select(func.count()).select_from(AgentSchedule).where(AgentSchedule.kind == "growth")) or 0) >= 10:
        raise Conflict("You can have up to ten schedules")
    s = AgentSchedule(org_id=org_of(db), **body.model_dump(), next_run_at=utcnow() + timedelta(days=body.every_days), created_by=p.user_id)
    db.add(s)
    audit(db, p.name, "schedule.created", s)
    db.flush()
    return {"id": s.id}


@router.patch("/schedules/{sid}")
def edit_schedule(sid: uuid.UUID, body: ScheduleIn, db: Db, p: Operator) -> dict[str, bool]:
    s = get_or_404(db, AgentSchedule, sid, "Schedule")
    if body.every_days != s.every_days or (body.enabled and not s.enabled):
        s.next_run_at = utcnow() + timedelta(days=body.every_days)
    s.objective, s.every_days, s.enabled = body.objective, body.every_days, body.enabled
    return {"ok": True}


@router.delete("/schedules/{sid}")
def delete_schedule(sid: uuid.UUID, db: Db, _: Operator) -> dict[str, bool]:
    db.delete(get_or_404(db, AgentSchedule, sid, "Schedule"))
    return {"ok": True}


# ---------------------------------------------------------------- approvals


def _approval(a: Approval) -> dict[str, Any]:
    return dump(a, "id", "kind", "title", "summary", "subject_type", "subject_id", "payload", "amount", "status", "run_id", "requested_by", "decided_at", "decision_note", "result", "created_at")


@router.get("/approvals")
def approvals(db: Db, _: Me, status: str = "pending") -> list[dict[str, Any]]:
    q = select(Approval).where(Approval.status != "superseded").order_by(Approval.created_at.desc()).limit(100)
    return [_approval(a) for a in db.scalars(q.where(Approval.status == "pending") if status == "pending" else q)]


class Decision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=500)


@router.post("/approvals/{aid}/decision")
def decide(aid: uuid.UUID, body: Decision, db: Db, p: Approver) -> dict[str, Any]:
    a = camp.decide(db, aid, body.approve, user_id=p.user_id, actor=p.name, note=body.note)
    if a.status == "approved" and a.kind == "publish_page":
        camp.execute_approval(db, a.id)  # no outside provider involved, so it can happen now
    elif a.status == "approved":
        enqueue(db, "execute_approval", a.id)
    db.flush()
    orchestrator.refresh_after_decision(db, a.run_id)
    return _approval(a)


@router.post("/approvals/{aid}/retry")
def retry(aid: uuid.UUID, db: Db, p: Approver) -> dict[str, Any]:
    """Ask again for something that failed to launch. It still needs a fresh decision."""
    a = get_or_404(db, Approval, aid, "Approval")
    if a.status != "failed":
        raise Conflict("Only a failed launch can be tried again")
    return _approval(camp.request_approval(db, camp.subject_of(db, a), run_id=a.run_id, by=p.name))


# ---------------------------------------------------------------- campaigns


@router.get("/campaigns")
def list_campaigns(db: Db, _: Me) -> dict[str, Any]:
    stats = {c["id"]: c for c in report(db, 90)["campaigns"]}
    rows = db.scalars(select(Campaign).where(Campaign.status != "cancelled").order_by(Campaign.created_at.desc()))
    pages = db.scalars(select(LandingPage).where(LandingPage.status != "archived").order_by(LandingPage.created_at.desc()))
    return {"campaigns": [dump(c, *CAMPAIGN, stats=stats.get(str(c.id))) for c in rows], "budget": money_state(db),
            "pages": [_page(db, x) for x in pages], "experiments": [_experiment(db, x) for x in db.scalars(select(Experiment).order_by(Experiment.created_at.desc()))]}


def _page(db: Session, x: LandingPage) -> dict[str, Any]:
    enquiries = db.scalar(select(func.count(func.distinct(Lead.id))).join(Campaign, Campaign.id == Lead.campaign_id).where(Campaign.landing_page_id == x.id)) or 0
    return dump(x, "id", "slug", "title", "kind", "language", "status", "views", "content", "published_at", url=camp.page_url(db, x), enquiries=enquiries)


def _experiment(db: Session, x: Experiment) -> dict[str, Any]:
    rows = optimiser.results(db, x)
    return dump(x, "id", "name", "hypothesis", "dimension", "status", "min_sample", results=rows, verdict=optimiser.verdict(x, rows))


class CampaignIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    channel: Literal["google_ads", "meta_ads", "referral", "email"]  # posts are planned under /social
    segment: Literal["b2b", "b2c"] = "b2c"
    content: dict[str, Any]
    budget_total: Decimal = Field(default=Decimal(0), ge=0, le=10**8)
    days: int = Field(default=30, ge=1, le=90)
    landing_page_id: uuid.UUID | None = None
    experiment_id: uuid.UUID | None = None
    variant: str = Field(default="", max_length=20)
    lead_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


@router.post("/campaigns")
def create_campaign(body: CampaignIn, db: Db, p: Marketer) -> dict[str, Any]:
    if body.landing_page_id:
        get_or_404(db, LandingPage, body.landing_page_id, "Page")
    c = camp.create_campaign(db, **body.model_dump(exclude={"lead_ids"}))
    if body.channel == "email":
        c.audience = {**c.audience, "same_words": True}
        added = 0
        for lid in body.lead_ids:
            lead = get_or_404(db, Lead, lid, "Lead")
            if lead.type == "b2b" and lead.email and lead.email_status != "invalid":
                camp.add_email_draft(db, c, lead, camp.fill(c.content["subject"], lead), camp.fill(c.content["body"], lead))
                added += 1
        if not added:
            raise Invalid("None of the chosen businesses has an email address you can use")
    audit(db, p.name, "campaign.created", c, channel=c.channel)
    return {"id": c.id}


@router.get("/campaigns/{cid}")
def read_campaign(cid: uuid.UUID, db: Db, _: Me) -> dict[str, Any]:
    c = get_or_404(db, Campaign, cid, "Campaign")
    page = db.get(LandingPage, c.landing_page_id) if c.landing_page_id else None
    daily = db.scalars(select(MetricDaily).where(MetricDaily.campaign_id == cid).order_by(MetricDaily.day))
    messages = db.execute(select(Message, Lead.name).join(Lead, Lead.id == Message.lead_id).where(Message.campaign_id == cid, Message.direction == "out").order_by(Message.at).limit(300)).all()
    leads = db.scalars(select(Lead).where(Lead.campaign_id == cid).order_by(Lead.created_at.desc()).limit(50))
    links = db.execute(select(ReferralLink, Lead.name).outerjoin(Lead, Lead.id == ReferralLink.referrer_lead_id).where(ReferralLink.campaign_id == cid)).all()
    stats = next((x for x in report(db, 90)["campaigns"] if x["id"] == str(cid)), None)
    return dump(c, *CAMPAIGN, "content", stats=stats, page=_page(db, page) if page else None, daily=[dump(m, "day", "impressions", "clicks", "spend") for m in daily],
                messages=[dump(m, "id", "lead_id", "to_address", "subject", "body", "status", "error", "at", lead=n) for m, n in messages],
                leads=[dump(x, "id", "name", "locality", "stage", "score", "created_at") for x in leads],
                approvals=[_approval(a) for a in db.scalars(select(Approval).where(Approval.subject_id == cid, Approval.status != "superseded").order_by(Approval.created_at.desc()))],
                posts=show(db, social.posts_of(db, cid)) if c.channel == "social" else [], ad_sets=meta_ads.performance(db, c) if c.channel == "meta_ads" else [],
                changes=[dump(x, "id", "kind", "title", "reason", "evidence", "amount", "at") for x in db.scalars(select(AdChange).where(AdChange.campaign_id == cid).order_by(AdChange.at.desc()).limit(40))],
                referral_links=[dump(x, "id", "code", "clicks", referrer=n, url=f"{camp.get_settings().public_web_url}/r/{x.code}") for x, n in links])


class CampaignEdit(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=120)
    content: dict[str, Any] | None = None
    budget_total: Decimal | None = Field(default=None, gt=0, le=10**8)
    days: int | None = Field(default=None, ge=1, le=90)
    messages: dict[uuid.UUID, dict[Literal["subject", "body"], str]] | None = None  # per-recipient email drafts
    send_at: AwareDatetime | Literal[""] | None = None  # emails only; empty means as soon as it is approved


@router.patch("/campaigns/{cid}")
def edit_campaign(cid: uuid.UUID, body: CampaignEdit, db: Db, p: Marketer) -> dict[str, bool]:
    """Edits are only possible before launch. Any approval already requested is withdrawn."""
    c = db.scalar(select(Campaign).where(Campaign.id == cid).with_for_update())
    if c is None or c.status not in ("draft", "pending_approval", "failed"):
        raise Conflict("Only a campaign that has not launched can be edited")
    if db.scalar(select(Approval.id).where(Approval.subject_id == cid, Approval.status.in_(("approved", "executing")))):
        raise Conflict("This campaign is being launched")
    c.name = body.name or c.name
    if body.content is not None:
        if c.channel == "social":
            raise Invalid("Edit the posts themselves")
        old, c.content = dict(c.content), validate_content(c.channel, body.content)
        if c.channel == "email" and c.audience.get("same_words") and any(old.get(k) != c.content[k] for k in ("subject", "body")):
            for draft, lead in db.execute(select(Message, Lead).join(Lead, Lead.id == Message.lead_id).where(Message.campaign_id == cid, Message.status == "draft")).tuples():
                draft.subject, draft.body = camp.fill(c.content["subject"], lead), camp.fill(c.content["body"], lead)
    if body.send_at is not None and c.channel == "email":
        c.audience = {**c.audience, "send_at": email_marketing.check_time(db, body.send_at).isoformat() if body.send_at else ""}
    if c.channel in camp.ADS:
        c.budget_total = body.budget_total or c.budget_total
        days = body.days or int(c.audience["days"])
        c.audience = {**c.audience, "days": days}
        if c.channel == "meta_ads":
            c.content, c.audience = meta_ads.prepare(db, dict(c.content), dict(c.audience), c.budget_total, days)
        c.daily_budget = (c.budget_total / days).quantize(Decimal("0.01"))
    for mid, change in (body.messages or {}).items():
        m = db.get(Message, mid)
        if m and m.campaign_id == cid and m.status == "draft":
            subject, text = change.get("subject", m.subject).strip(), change.get("body", m.body).strip()
            if not 3 <= len(subject) <= 200 or not 20 <= len(text) <= 5000:
                raise Invalid("Emails need a subject and at least 20 characters of text")
            m.subject, m.body = subject, text
    c.status = "draft"
    camp.invalidate_approvals(db, cid)
    audit(db, p.name, "campaign.edited", c)
    return {"ok": True}


@router.post("/campaigns/{cid}/submit")
def submit_campaign(cid: uuid.UUID, db: Db, p: Marketer) -> dict[str, Any]:
    return _approval(camp.request_approval(db, get_or_404(db, Campaign, cid, "Campaign"), by=p.name))


class StatusIn(BaseModel):
    status: Literal["active", "paused", "completed", "cancelled"]


@router.post("/campaigns/{cid}/status")
def campaign_status(cid: uuid.UUID, body: StatusIn, db: Db, p: Marketer) -> dict[str, bool]:
    c = db.scalar(select(Campaign).where(Campaign.id == cid).with_for_update())
    camp.set_status(db, c or get_or_404(db, Campaign, cid, "Campaign"), body.status, actor=p.name)
    if body.status == "active" and c and c.channel == "email":
        enqueue(db, "send_campaign", cid)
    return {"ok": True}


@router.delete("/campaigns/{cid}/messages/{mid}")
def drop_recipient(cid: uuid.UUID, mid: uuid.UUID, db: Db, _: Marketer) -> dict[str, bool]:
    m = get_or_404(db, Message, mid, "Email")
    if m.campaign_id != cid or m.status != "draft":
        raise Conflict("Only unsent drafts can be removed")
    db.delete(m)
    camp.invalidate_approvals(db, cid)
    get_or_404(db, Campaign, cid, "Campaign").status = "draft"
    return {"ok": True}


class ReferralIn(BaseModel):
    lead_id: uuid.UUID | None = None


@router.post("/campaigns/{cid}/referral-links")
def add_referral_link(cid: uuid.UUID, body: ReferralIn, db: Db, _: Annotated[Principal, Depends(need("leads"))]) -> dict[str, str]:
    if body.lead_id:
        get_or_404(db, Lead, body.lead_id, "Customer")
    link = camp.referral_link(db, get_or_404(db, Campaign, cid, "Campaign"), body.lead_id)
    return {"code": link.code, "url": f"{camp.get_settings().public_web_url}/r/{link.code}"}


class PageIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    content: dict[str, Any]
    language: Literal["en", "ta"] = "en"


@router.post("/pages")
def create_page(body: PageIn, db: Db, p: Marketer) -> dict[str, Any]:
    page = camp.create_page(db, title=body.title, content=body.content, language=body.language)
    audit(db, p.name, "page.created", page)
    return _page(db, page)


@router.put("/pages/{pid}")
def edit_page(pid: uuid.UUID, body: PageIn, db: Db, p: Marketer) -> dict[str, Any]:
    """Editing takes a page back to draft: the public must only see what was approved."""
    page = get_or_404(db, LandingPage, pid, "Page")
    if page.status == "published" and db.scalar(select(Campaign.id).where(Campaign.landing_page_id == pid, Campaign.status == "active", Campaign.channel.in_(camp.ADS)).limit(1)):
        raise Conflict("Live ads lead to this page. Pause them before changing it.")
    clean = validate_content("landing_page", {"title": body.title, "content": body.content})
    page.title, page.content, page.language, page.status = clean["title"], clean["content"], body.language, "draft"
    camp.invalidate_approvals(db, pid)
    audit(db, p.name, "page.edited", page)
    return _page(db, page)


@router.post("/pages/{pid}/submit")
def submit_page(pid: uuid.UUID, db: Db, p: Marketer) -> dict[str, Any]:
    return _approval(camp.request_approval(db, get_or_404(db, LandingPage, pid, "Page"), by=p.name))


@router.get("/content-schema/{channel}")
def content_schema(channel: str, _: Me) -> dict[str, Any]:
    if channel not in CONTENT_MODELS:
        raise Invalid("Unknown channel")
    return CONTENT_MODELS[channel].model_json_schema()


# ---------------------------------------------------------------- measurement


@router.get("/analytics")
def analytics(db: Db, _: Me, days: int = 30) -> dict[str, Any]:
    if days not in (7, 14, 30, 90):
        raise Invalid("Choose 7, 14, 30 or 90 days")
    return {**report(db, days), "experiments": [_experiment(db, x) for x in db.scalars(select(Experiment))], "budget": money_state(db)}


def _rec(x: Recommendation) -> dict[str, Any]:
    return dump(x, "id", "kind", "title", "rationale", "evidence", "data_quality", "action", "status", "created_at")


@router.get("/recommendations")
def recommendations(db: Db, _: Me) -> list[dict[str, Any]]:
    return [_rec(x) for x in db.scalars(select(Recommendation).where(Recommendation.status == "open").order_by(Recommendation.created_at.desc()))]


@router.post("/recommendations/refresh")
def refresh_recommendations(db: Db, _: Marketer) -> list[dict[str, Any]]:
    return [_rec(x) for x in optimiser.generate(db)]


@router.post("/recommendations/{rid}/{verb}")
def act_on_recommendation(rid: uuid.UUID, verb: Literal["accept", "dismiss"], db: Db, p: Marketer) -> dict[str, Any]:
    x = db.scalar(select(Recommendation).where(Recommendation.id == rid).with_for_update())
    rec = x or get_or_404(db, Recommendation, rid, "Recommendation")
    if verb == "dismiss":
        rec.status = "dismissed"
        return {"message": "Dismissed"}
    if rec.action.get("type") == "increase_budget" and not p.can("approve"):
        raise Conflict("Only an owner or admin can approve spending")
    if rec.action.get("type") == "ask_agent":
        return {"message": "", "objective": rec.action.get("objective", "")}
    return optimiser.apply(db, rec, actor=p.name, user_id=p.user_id)


# ---------------------------------------------------------------- opportunity map


@router.get("/areas")
def areas(db: Db, _: Me) -> dict[str, Any]:
    props = db.scalars(select(PropertyAssessment).order_by(PropertyAssessment.created_at).limit(600))
    leads = db.scalars(select(Lead).where(Lead.type == "b2b", Lead.lat.is_not(None)).limit(500))
    return {"areas": [dump(a, "id", "name", "segment", "lat", "lng", "score", "confidence", "signals", "detail", "missing", "source", "retrieved_at")
                      for a in db.scalars(select(MarketArea).order_by(MarketArea.score.desc()))],
            "properties": [dump(x, "id", "label", "segment", "area_name", "lat", "lng", "coverage", "data", "source", "lead_id") for x in props],
            "businesses": [dump(x, "id", "name", "category", "lat", "lng", "score", "stage", "locality") for x in leads]}
