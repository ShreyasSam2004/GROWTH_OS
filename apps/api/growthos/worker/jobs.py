"""Job bodies. Celery tasks and tests call these; each is safe to run more than once."""
import logging
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from growthos.agent import email_agent, orchestrator, sales
from growthos.config import get_settings
from growthos.core.db import after_commit, now, org_of, system_session, tenant_session, utcnow
from growthos.core.errors import DomainError
from growthos.models import (
    AgentRun,
    AgentSchedule,
    Appointment,
    Approval,
    Campaign,
    Conversation,
    Evidence,
    Lead,
    MediaJob,
    Message,
    Organization,
    SimEvent,
    SocialPost,
    WebhookEvent,
)
from growthos.services import (
    ai_media,
    appointments,
    autopilot,
    campaigns,
    email_marketing,
    followups,
    inbound,
    meta_ads,
    optimiser,
    simulator,
    social,
)
from growthos.services.common import activity, get_org, norm_phone

log = logging.getLogger(__name__)


def enqueue(db: Session, job: str, *args: Any) -> None:
    """Queue a job for this organisation after the current transaction commits. If the broker is down the
    row it refers to is still in a pending state, and `recover` picks it up."""
    org_id = org_of(db)

    def send() -> None:
        if get_settings().run_jobs_inline:
            JOBS[job](org_id, *args)
            return
        from growthos.worker.app import celery

        try:
            celery.send_task("growthos.job", args=[job, str(org_id), *map(str, args)])
        except Exception:
            log.exception("could not queue %s; the recovery sweep will retry it", job)

    after_commit(db, send)


def run_agent(org_id: uuid.UUID, run_id: uuid.UUID) -> None:
    with tenant_session(org_id) as db:
        kind = db.scalar(select(AgentRun.kind).where(AgentRun.id == run_id))
    (email_agent.execute if kind == "email" else orchestrator.execute_run)(org_id, run_id)


def email_repeats(org_id: uuid.UUID) -> None:
    with tenant_session(org_id) as db:
        for run_id in email_marketing.start_due(db):
            enqueue(db, "run_agent", run_id)


def execute_approval(org_id: uuid.UUID, approval_id: uuid.UUID) -> None:
    with tenant_session(org_id) as db:
        try:
            a = campaigns.execute_approval(db, approval_id)
        except DomainError as e:
            log.info("approval %s not executed: %s", approval_id, e.code)
            return
        orchestrator.refresh_after_decision(db, a.run_id)
        if a.status == "executed" and a.subject_type == "campaign":
            c = db.get(Campaign, a.subject_id)
            if c and c.channel == "email":
                enqueue(db, "send_campaign", c.id)
            if c and c.channel == "social" and c.content.get("timing") == "now":
                for p in social.posts_of(db, c.id, "scheduled"):
                    enqueue(db, "publish_post", p.id)


def send_campaign(org_id: uuid.UUID, campaign_id: uuid.UUID) -> None:
    with tenant_session(org_id) as db:
        campaigns.send_campaign_batch(db, campaign_id)


def publish_post(org_id: uuid.UUID, post_id: uuid.UUID) -> None:
    with tenant_session(org_id) as db:
        social.publish(db, post_id)


def make_media(org_id: uuid.UUID, job_id: uuid.UUID) -> None:
    """Have one picture or video made, then let whatever waited for it go on."""
    with tenant_session(org_id) as db:
        job = ai_media.make(db, job_id) or db.get(MediaJob, job_id)  # one that is done already may still have something waiting
        if job is None or job.status != "done":
            return
        plans = list(db.scalars(select(SocialPost.campaign_id).where(SocialPost.media_job_id == job.id).distinct()))
        social.media_ready(db, job)
        meta_ads.media_ready(db, job)
        for a in autopilot.go_on(db, plans):
            enqueue(db, "execute_approval", a.id)


def process_webhook(org_id: uuid.UUID, event_id: uuid.UUID) -> None:
    """Handle one stored provider event. Failures are kept and retried by `recover`."""
    try:
        with tenant_session(org_id) as db:
            e = db.scalar(select(WebhookEvent).where(WebhookEvent.id == event_id, WebhookEvent.status.in_(("received", "failed"))).with_for_update(skip_locked=True))
            if e is None:
                return
            if e.provider == "whatsapp":
                _whatsapp(db, e.payload)
            elif e.provider == "whatsapp_status":
                _whatsapp_status(db, e.payload)
            elif e.provider == "meta_lead":
                inbound.ingest_meta_lead(db, e.payload["leadgen_id"])
            e.status = "processed"
    except Exception as ex:
        log.warning("webhook %s failed: %s", event_id, type(ex).__name__)
        with tenant_session(org_id) as db:
            db.execute(update(WebhookEvent).where(WebhookEvent.id == event_id).values(status="failed", attempts=WebhookEvent.attempts + 1, error=str(ex)[:300]))


def _whatsapp(db: Session, p: dict[str, Any]) -> None:
    phone = norm_phone("+" + p["from"].lstrip("+")) or "+" + p["from"].lstrip("+")
    sales.receive_whatsapp(db, phone, p.get("name", ""), p.get("text") or "[This customer sent a file or an unsupported message]", p["id"])


def _whatsapp_status(db: Session, p: dict[str, Any]) -> None:
    msg = db.scalar(select(Message).where(Message.provider_message_id == p["id"]))
    if msg and p["status"] in ("delivered", "failed") and msg.status in ("sent", "sending"):
        msg.status, msg.error = p["status"], p.get("error", "")


def tick(org_id: uuid.UUID) -> None:
    """Frequent housekeeping for one organisation."""
    with tenant_session(org_id) as db:
        followups.process_due(db)
        if get_org(db).mode == "demo":
            simulator.process_events(db)
        for cid in db.scalars(select(Campaign.id).where(Campaign.channel == "email", Campaign.status == "active",
                                                        Campaign.id.in_(select(Message.campaign_id).where(Message.status == "queued")))):
            enqueue(db, "send_campaign", cid)
        for pid in social.due_ids(db):
            enqueue(db, "publish_post", pid)
        enqueue(db, "email_repeats")
        t = utcnow()
        for s in db.scalars(select(AgentSchedule).where(AgentSchedule.kind == "growth", AgentSchedule.enabled, AgentSchedule.next_run_at <= t).with_for_update(skip_locked=True)):
            s.next_run_at = t + timedelta(days=s.every_days)
            try:
                run = orchestrator.create_run(db, s.objective, user_id=s.created_by, schedule_id=s.id)
            except DomainError as e:
                log.info("scheduled run skipped: %s", e.code)
                continue
            enqueue(db, "run_agent", run.id)


def recover(org_id: uuid.UUID) -> None:
    """Find work whose job was lost or whose worker died, and put it back on the queue."""
    t = utcnow()
    with tenant_session(org_id) as db:
        stale = t - timedelta(seconds=get_settings().agent_stall_seconds)
        for r in db.scalars(select(AgentRun).where(((AgentRun.status == "queued") & (AgentRun.created_at < t - timedelta(minutes=1)))
                                                   | ((AgentRun.status == "running") & (AgentRun.heartbeat_at < stale)))):
            enqueue(db, "run_agent", r.id)
        minutes = Approval.decided_at < now(db) - timedelta(minutes=10)
        # Provider launches are idempotent (looked up by name or keyed), so an interrupted one can be repeated.
        db.execute(update(Approval).where(Approval.status == "executing", minutes).values(status="approved"))
        for a in db.scalars(select(Approval).where(Approval.status == "approved", Approval.decided_at < now(db) - timedelta(minutes=1))):
            enqueue(db, "execute_approval", a.id)
        db.execute(update(Message).where(Message.status == "sending", Message.at < now(db) - timedelta(minutes=10)).values(
            status="failed", error="Sending was interrupted. It may have been delivered, so it was not repeated."))
        for e in db.scalars(select(WebhookEvent).where(WebhookEvent.status.in_(("received", "failed")), WebhookEvent.attempts < 5,
                                                       WebhookEvent.created_at < t - timedelta(minutes=1)).limit(50)):
            enqueue(db, "process_webhook", e.id)
        for job_id in ai_media.sweep(db):
            enqueue(db, "make_media", job_id)


def hourly(org_id: uuid.UUID) -> None:
    """Each part stands alone: one broken integration must not stop the others."""
    def metrics(db: Session) -> None:
        for c in db.scalars(select(Campaign).where(Campaign.channel.in_(campaigns.ADS), Campaign.status.in_(("active", "launching", "paused")))):
            try:
                campaigns.sync_metrics(db, c)
            except DomainError as e:
                c.last_error = e.message

    def calendar(db: Session) -> None:
        for a in db.scalars(select(Appointment).where(Appointment.calendar_status == "failed", Appointment.starts_at > now(db)).limit(20)):
            appointments.sync_calendar(db, a)

    def mailbox(db: Session) -> None:
        inbound.poll_mailbox(db)

    def rules(db: Session) -> None:
        optimiser.auto_rules(db)
        optimiser.generate(db)

    def insights(db: Session) -> None:
        social.refresh_insights(db)

    def tuning(db: Session) -> None:
        autopilot.tune_all(db)

    def content_plan(db: Session) -> None:
        if a := autopilot.fill_calendar(db):
            enqueue(db, "execute_approval", a.id)

    def new_campaign(db: Session) -> None:
        autopilot.draft_campaign(db)

    for part in (metrics, calendar, mailbox, insights, tuning, rules, content_plan, new_campaign):
        try:
            with tenant_session(org_id) as db:
                part(db)
        except DomainError as e:
            if e.code != "integration_not_configured":
                log.warning("hourly %s failed: %s", part.__name__, e.code)


def retention(org_id: uuid.UUID) -> dict[str, int]:
    """Delete personal data past its retention period, and expire provider content we may not keep."""
    with tenant_session(org_id) as db:
        org, t = get_org(db), now(db)
        days = int(org.settings.get("retention_days", 730))
        old = db.execute(delete(Lead).where(Lead.stage.in_(("discovered", "lost")), Lead.updated_at < t - timedelta(days=days))).rowcount  # type: ignore[attr-defined]
        expired = 0
        for lead in db.scalars(select(Lead).where(Lead.provider_content_expires_at < t)):
            db.execute(delete(Evidence).where(Evidence.lead_id == lead.id, Evidence.source == "Google Maps"))
            lead.lat = lead.lng = lead.provider_content_expires_at = None
            lead.address = ""
            expired += 1
        db.execute(update(AgentRun).where(AgentRun.finished_at < utcnow() - timedelta(days=90)).values(transcript=[]))
        db.execute(delete(WebhookEvent).where(WebhookEvent.created_at < utcnow() - timedelta(days=30)))
        db.execute(delete(SimEvent).where(SimEvent.processed_at.is_not(None)))
        db.execute(update(Conversation).where(Conversation.lead_id.is_(None), Conversation.last_message_at < t - timedelta(days=90)).values(status="closed"))
        if old:
            activity(db, "retention", f"Deleted {old} old records under your retention policy")
        return {"deleted": old, "expired": expired}


def for_every_org(job: Callable[[uuid.UUID], Any]) -> None:
    with system_session() as db:
        ids = list(db.scalars(select(Organization.id).where(Organization.onboarded_at.is_not(None))))
    for org_id in ids:
        try:
            job(org_id)
        except Exception:
            log.exception("%s failed for organisation %s", job.__name__, org_id)


JOBS: dict[str, Callable[..., Any]] = {f.__name__: f for f in (run_agent, email_repeats, execute_approval, send_campaign, publish_post, make_media, process_webhook, tick, recover, hourly, retention)}
