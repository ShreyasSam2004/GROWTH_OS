"""Campaign lifecycle, approvals and budgets.

draft -> pending_approval -> launching -> active -> paused/completed. A campaign becomes `active` only after
the provider has confirmed it.
"""
import logging
import secrets
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from growthos.adapters.registry import get_adapter, is_connected, org_mode
from growthos.adapters.types import AdSpec
from growthos.config import get_settings
from growthos.core.db import now, org_of
from growthos.core.errors import ApprovalRequired, BudgetExceeded, Conflict, DomainError, Invalid
from growthos.core.money import inr
from growthos.core.security import content_hash
from growthos.models import (
    Approval,
    BudgetEntry,
    Campaign,
    LandingPage,
    Lead,
    Message,
    MetricDaily,
    ReferralLink,
)
from growthos.services.common import (
    activity,
    audit,
    budget_month,
    ensure_not_paused,
    get_or_404,
    get_org,
    month_of,
    slugify,
)
from growthos.services.content import validate_content
from growthos.services.followups import cancel_followups, schedule

log = logging.getLogger(__name__)
ADS = ("google_ads", "meta_ads")
CHANNEL_LABEL = {"email": "Email outreach", "google_ads": "Google search ads", "meta_ads": "Facebook and Instagram ads", "seo": "Search content",
                 "social": "Facebook and Instagram posts", "referral": "Referral programme", "landing_page": "Landing page"}


# ---------------------------------------------------------------- budget


def committed(db: Session) -> Decimal:
    """The most that can be spent this month: what was promised this month, and what campaigns from earlier
    months had not yet spent when this one began."""
    first = month_of(db)
    net = func.sum(case((BudgetEntry.kind == "commit", BudgetEntry.amount), (BudgetEntry.kind == "release", -BudgetEntry.amount), else_=0))
    this_month = db.scalar(select(net).where(BudgetEntry.month == first)) or Decimal(0)
    earlier = {cid: amount for cid, amount in db.execute(select(BudgetEntry.campaign_id, net).where(BudgetEntry.month < first).group_by(BudgetEntry.campaign_id)) if cid and amount > 0}
    gone = {cid: amount for cid, amount in db.execute(select(MetricDaily.campaign_id, func.sum(MetricDaily.spend)).where(
        MetricDaily.day < first, MetricDaily.campaign_id.in_(earlier)).group_by(MetricDaily.campaign_id))} if earlier else {}
    return this_month + sum((max(amount - (gone.get(cid) or Decimal(0)), Decimal(0)) for cid, amount in earlier.items()), Decimal(0))


def spent(db: Session, campaign_id: uuid.UUID | None = None) -> Decimal:
    q = select(func.coalesce(func.sum(MetricDaily.spend), 0))
    q = q.where(MetricDaily.campaign_id == campaign_id) if campaign_id else q.where(MetricDaily.day >= month_of(db))
    return db.scalar(q) or Decimal(0)


def commit_budget(db: Session, campaign: Campaign, amount: Decimal, key: str, note: str = "") -> None:
    """Reserve money under a row lock so two launches cannot both take the last rupee."""
    limit = budget_month(db, lock=True).marketing_limit
    if db.scalar(select(BudgetEntry.id).where(BudgetEntry.idempotency_key == key)):
        return
    used = committed(db)
    if used + amount > limit:
        raise BudgetExceeded(f"This needs {inr(amount)} but only {inr(max(limit - used, Decimal(0)))} of this month's {inr(limit)} budget is free.",
                             needed=str(amount), available=str(max(limit - used, Decimal(0))))
    db.add(BudgetEntry(org_id=org_of(db), month=month_of(db), kind="commit", amount=amount, campaign_id=campaign.id, idempotency_key=key, note=note))
    db.flush()


def release_unspent(db: Session, campaign: Campaign) -> None:
    """Return the unspent part of a finished campaign to the month it was reserved in."""
    used = spent(db, campaign.id)
    for entry in db.scalars(select(BudgetEntry).where(BudgetEntry.campaign_id == campaign.id, BudgetEntry.kind == "commit").order_by(BudgetEntry.created_at)):
        unused = max(entry.amount - used, Decimal(0))
        used = max(used - entry.amount, Decimal(0))  # what this entry did not cover comes out of the next one
        if unused > 0:
            db.execute(insert(BudgetEntry).values(org_id=org_of(db), month=entry.month, kind="release", amount=unused, campaign_id=campaign.id,
                                                  idempotency_key=f"release:{entry.id}").on_conflict_do_nothing())


# ---------------------------------------------------------------- drafting


def create_campaign(db: Session, *, name: str, channel: str, segment: str, content: dict[str, Any], audience: dict[str, Any] | None = None,
                    budget_total: Decimal = Decimal(0), days: int = 30, rationale: str = "", run_id: uuid.UUID | None = None,
                    landing_page_id: uuid.UUID | None = None, experiment_id: uuid.UUID | None = None, variant: str = "") -> Campaign:
    if channel not in CHANNEL_LABEL:
        raise Invalid("Unknown marketing channel")
    if channel in ADS and budget_total <= 0:
        raise Invalid("Advertising campaigns need a budget")
    days = max(1, min(days, 90))
    content, audience = validate_content(channel, content), {**(audience or {}), "days": days}
    if channel == "meta_ads":
        from growthos.services import meta_ads

        content, audience = meta_ads.prepare(db, content, audience, budget_total, days)
    c = Campaign(org_id=org_of(db), name=name[:120], channel=channel, segment=segment, content=content, audience=audience, budget_total=budget_total if channel in ADS else Decimal(0),
                 daily_budget=(budget_total / days).quantize(Decimal("0.01")) if channel in ADS else Decimal(0), rationale=rationale, run_id=run_id,
                 landing_page_id=landing_page_id, experiment_id=experiment_id, variant=variant, simulated=org_mode(db) == "demo", created_at=now(db))
    db.add(c)
    db.flush()
    activity(db, "campaign", f"Drafted {name}", campaign_id=c.id, actor="agent" if run_id else "human")
    return c


def add_email_draft(db: Session, campaign: Campaign, lead: Lead, subject: str, body: str) -> None:
    db.execute(insert(Message).values(
        org_id=org_of(db), lead_id=lead.id, campaign_id=campaign.id, direction="out", channel="email", sender="ai", to_address=lead.email,
        subject=subject, body=body, status="draft", idempotency_key=f"campaign:{campaign.id}:{lead.id}", at=now(db), simulated=campaign.simulated)
        .on_conflict_do_nothing())


def create_page(db: Session, *, title: str, content: dict[str, Any], kind: str = "landing", language: str = "en", run_id: uuid.UUID | None = None) -> LandingPage:
    plan = validate_content("landing_page", {"title": title, "content": content})
    base = slugify(title)
    slug = base
    while db.scalar(select(LandingPage.id).where(LandingPage.slug == slug)):
        slug = f"{base}-{secrets.token_hex(2)}"
    page = LandingPage(org_id=org_of(db), slug=slug, title=plan["title"], content=plan["content"], kind=kind, language=language, run_id=run_id, created_at=now(db))
    db.add(page)
    db.flush()
    return page


def page_url(db: Session, page: LandingPage, campaign: Campaign | None = None) -> str:
    return f"{get_settings().public_web_url}/p/{get_org(db).slug}/{page.slug}" + (f"?c={campaign.id}" if campaign else "")


# ---------------------------------------------------------------- approvals


def snapshot(db: Session, subject: Campaign | LandingPage) -> dict[str, Any]:
    """Exactly what the owner reviews and what will be executed."""
    if isinstance(subject, LandingPage):
        return {"title": subject.title, "slug": subject.slug, "content": dict(subject.content), "language": subject.language}
    data: dict[str, Any] = {
        "name": subject.name, "channel": subject.channel, "content": dict(subject.content), "audience": dict(subject.audience),
        "budget_total": str(Decimal(subject.budget_total).quantize(Decimal("0.01"))), "daily_budget": str(Decimal(subject.daily_budget).quantize(Decimal("0.01"))),
        "landing_page_id": str(subject.landing_page_id) if subject.landing_page_id else None}
    if subject.channel == "email":
        rows = db.execute(select(Message.to_address, Message.subject, Message.body).where(
            Message.campaign_id == subject.id, Message.status == "draft").order_by(Message.to_address))
        data["messages"] = [{"to": t, "subject": s, "body": b} for t, s, b in rows]
    if subject.channel == "social":
        from growthos.services import social

        data["posts"] = [social.payload(db, x) for x in social.posts_of(db, subject.id, "draft")]
    return data


def send_at(c: Campaign) -> datetime | None:
    """When an email campaign may start. None means as soon as it is approved."""
    at = c.audience.get("send_at") if c.channel == "email" else None
    return datetime.fromisoformat(at) if at else None


def require_mailbox(db: Session) -> None:
    if not is_connected(db, "email"):
        raise Conflict("Connect your mailbox in Integrations first, so there is an address to send from")


def request_approval(db: Session, subject: Campaign | LandingPage, *, run_id: uuid.UUID | None = None, by: str = "agent") -> Approval:
    db.flush()
    kind = "publish_page" if isinstance(subject, LandingPage) else "launch_campaign"
    if subject.status not in ("draft", "pending_approval", "failed"):
        raise Conflict("This has already been approved or launched")
    payload = snapshot(db, subject)
    if isinstance(subject, Campaign) and subject.channel == "email" and not payload["messages"]:
        raise Invalid("Add at least one recipient before asking for approval")
    if isinstance(subject, Campaign) and subject.channel in ("social", "meta_ads"):
        _check_meta(db, subject)
    digest = content_hash(payload)
    current = db.scalar(select(Approval).where(Approval.subject_id == subject.id, Approval.kind == kind, Approval.status.in_(("pending", "approved", "executing"))))
    if current:
        if current.payload_hash == digest:
            return current
        if current.status != "pending":
            raise Conflict("This is already being launched")
        current.status = "superseded"
        db.flush()
    if isinstance(subject, LandingPage):
        title, summary, amount = f"Publish page: {subject.title}", "Makes this page public on the web.", Decimal(0)
    else:
        amount = subject.budget_total
        asked = subject.channel == "social" and subject.content.get("timing")
        title = f"Publish post: {subject.name}" if asked else f"Launch {CHANNEL_LABEL[subject.channel]}: {subject.name}"
        summary = (f"Spends up to {inr(amount)} over {subject.audience['days']} days ({inr(subject.daily_budget)} a day)." if subject.channel in ADS
                   else _email_summary(db, subject, len(payload["messages"])) if subject.channel == "email"
                   else _post_summary(db, payload["posts"], str(asked)) if asked and payload.get("posts")
                   else _plan_summary(payload["posts"]) if payload.get("posts") else "Makes this content available for use.")
        subject.status = "pending_approval"
    a = Approval(org_id=org_of(db), kind=kind, title=title, summary=summary, subject_type="landing_page" if isinstance(subject, LandingPage) else "campaign", subject_id=subject.id,
                 payload=payload, payload_hash=digest, amount=amount, run_id=run_id, requested_by=by, created_at=now(db))
    db.add(a)
    db.flush()
    return a


def unfinished(db: Session, payload: dict[str, Any]) -> str:
    """Why this cannot be approved yet: a picture or video in it is still being made, or could not be made."""
    from growthos.models import MediaJob

    content = payload.get("content") or {}
    ids = {x["media_job"] for x in (*(payload.get("posts") or []), content, *(content.get("variants") or [])) if x.get("media_job") and not x.get("media_id")}
    if not ids:
        return ""
    states = set(db.scalars(select(MediaJob.status).where(MediaJob.id.in_(map(uuid.UUID, ids)))))
    if states <= {"queued", "making", "done"} and states:
        return "The pictures or videos are still being made. You can approve this as soon as you can see them."
    return "A picture or video could not be made. Open it to try again, or choose another kind of picture."


def refresh_approval(db: Session, c: Campaign) -> Approval | None:
    """Bring a waiting request up to date once its pictures exist. Nobody could approve it until now."""
    db.flush()
    a = db.scalar(select(Approval).where(Approval.subject_id == c.id, Approval.status == "pending").with_for_update())
    if a is None or not unfinished(db, a.payload):
        return None
    a.payload = snapshot(db, c)
    a.payload_hash = content_hash(a.payload)
    db.flush()
    return a


def _check_meta(db: Session, c: Campaign) -> None:
    """Meta's rules, checked before the owner is asked to approve anything."""
    from growthos.services import meta_ads, social

    if c.channel == "meta_ads":
        meta_ads.require_ready(db, c)
    else:
        social.check_plan(db, c)


def _when(db: Session, moment: datetime) -> str:
    at = moment.astimezone(ZoneInfo(get_org(db).timezone))
    return f"on {at:%A} {at.day} {at:%B} at {at.hour % 12 or 12}:{at:%M} {'am' if at.hour < 12 else 'pm'}"


def _email_summary(db: Session, c: Campaign, n: int) -> str:
    follow, at = len(c.content.get("follow_ups", [])), send_at(c)
    return (f"Sends {n} email{'s' if n != 1 else ''} {_when(db, at) if at else 'as soon as you approve it'}"
            + (f", with up to {follow} follow-up{'s' if follow != 1 else ''} each." if follow else ". No follow-ups."))


def _post_summary(db: Session, posts: list[dict[str, Any]], timing: str) -> str:
    where = " and ".join(sorted({p["platform"].capitalize() for p in posts}))
    when = "as soon as you approve it" if timing == "now" else _when(db, datetime.fromisoformat(posts[0]["at"]))
    return f"Publishes this post on {where} {when}. Costs nothing."


def _plan_summary(posts: list[dict[str, Any]]) -> str:
    days = sorted({p["at"][:10] for p in posts})
    reels = len({p["at"] for p in posts if p["format"] == "reel"})
    times = len({p["at"] for p in posts})
    where = " and ".join(sorted({p["platform"].capitalize() for p in posts}))
    return (f"Publishes {times} post{'s' if times != 1 else ''}{f', including {reels} reel' + ('s' if reels != 1 else '') if reels else ''} on {where}, by {len(days)} "
            f"date{'s' if len(days) != 1 else ''} on the calendar. Costs nothing.")


def approve_by_policy(db: Session, a: Approval, note: str) -> None:
    """Approve under a standing permission the owner gave earlier. Recorded as that, never as a personal decision."""
    a.status, a.decided_at, a.decision_note = "approved", now(db), note
    audit(db, "autopilot", "approval.approved", a, title=a.title, amount=str(a.amount), note=note)
    db.flush()


def subject_of(db: Session, a: Approval) -> Any:
    return get_or_404(db, Campaign if a.subject_type == "campaign" else LandingPage, a.subject_id, "The item for this approval")


def decide(db: Session, approval_id: uuid.UUID, approve: bool, *, user_id: uuid.UUID, actor: str, note: str = "") -> Approval:
    a = db.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
    if a is None:
        raise Invalid("Approval not found")
    if a.status != "pending":
        raise Conflict(f"This was already {a.status}")
    subject = subject_of(db, a)
    if approve and (why := unfinished(db, a.payload)):
        raise Conflict(why)
    if approve and content_hash(snapshot(db, subject)) != a.payload_hash:
        raise Conflict("The content changed after this was submitted. Review the new version.")
    if approve and isinstance(subject, Campaign) and subject.channel in ADS and subject.landing_page_id:
        page = db.get(LandingPage, subject.landing_page_id)
        if page and page.status != "published":
            raise Conflict(f"Approve the page \u201c{page.title}\u201d first, so people who click the ad have somewhere to go")
    if approve and isinstance(subject, Campaign) and subject.channel == "email":
        require_mailbox(db)
    if approve and isinstance(subject, Campaign) and subject.channel == "meta_ads":
        from growthos.services import meta_ads

        meta_ads.require_account(db)
    if approve and isinstance(subject, Campaign) and subject.channel == "social" and a.payload.get("posts"):
        from growthos.services import social

        social.check_time(db, subject)
        social.require_connection(db, {p["platform"] for p in a.payload["posts"]})
        page = db.get(LandingPage, subject.landing_page_id) if subject.landing_page_id else None
        if page and page.status != "published":
            raise Conflict(f"Approve the page \u201c{page.title}\u201d first, because these posts link to it")
    a.status = "approved" if approve else "rejected"
    a.decided_by, a.decided_at, a.decision_note = user_id, now(db), note
    if not approve and isinstance(subject, Campaign):
        subject.status = "draft"
    audit(db, actor, "approval.approved" if approve else "approval.rejected", a, title=a.title, amount=str(a.amount), note=note)
    db.flush()
    return a


def invalidate_approvals(db: Session, subject_id: uuid.UUID) -> None:
    """Editing content withdraws any approval request for the old version."""
    db.execute(update(Approval).where(Approval.subject_id == subject_id, Approval.status == "pending").values(status="superseded"))


# ---------------------------------------------------------------- execution


def execute_approval(db: Session, approval_id: uuid.UUID) -> Approval:
    """Carry out an approved action exactly once. Commits as it goes so provider results are never lost."""
    ensure_not_paused(db)
    claimed = db.execute(update(Approval).where(Approval.id == approval_id, Approval.status == "approved").values(status="executing")
                         .returning(Approval.id)).scalar()
    a = get_or_404(db, Approval, approval_id, "Approval")
    if claimed is None:
        db.refresh(a)
        if a.status == "pending":
            raise ApprovalRequired("This has not been approved yet")
        return a
    db.refresh(a)
    subject = subject_of(db, a)
    try:
        if content_hash(snapshot(db, subject)) != a.payload_hash:
            raise Conflict("The content changed after approval, so nothing was launched")
        a.result = _publish_page(db, subject) if isinstance(subject, LandingPage) else _launch(db, subject, a)
        a.status = "executed"
    except DomainError as e:
        a.status, a.result = "failed", {"error": e.message, "code": e.code}
        if isinstance(subject, Campaign):
            subject.status, subject.last_error = "failed", e.message
            if not e.details.get("outcome_unknown"):
                release_unspent(db, subject)
        activity(db, "error", f"Could not complete: {a.title}", body=e.message, campaign_id=subject.id if isinstance(subject, Campaign) else None)
    audit(db, "system", f"approval.{a.status}", a, **{**a.result, "title": a.title})
    db.commit()
    return a


def _publish_page(db: Session, page: LandingPage) -> dict[str, Any]:
    page.status, page.published_at = "published", now(db)
    return {"url": page_url(db, page)}


def _launch(db: Session, c: Campaign, a: Approval) -> dict[str, Any]:
    c.status, c.last_error = "launching", ""
    if c.channel in ADS:
        return _launch_ads(db, c, a)
    c.started_at = now(db)
    if c.channel == "email":
        n = db.execute(update(Message).where(Message.campaign_id == c.id, Message.status == "draft").values(status="queued")).rowcount  # type: ignore[attr-defined]
        c.status, c.provider_confirmed_at = "active", now(db)
        return {"queued": n}
    if c.channel == "seo" and c.landing_page_id:
        _publish_page(db, get_or_404(db, LandingPage, c.landing_page_id, "Page"))
    c.status = "active"
    if c.channel == "social":
        from growthos.services import social

        done = social.schedule(db, c)
        return done if done["scheduled"] else {"note": "Ready to use. Post this content from your own accounts."}
    return {"note": "Live"}


def _launch_ads(db: Session, c: Campaign, a: Approval) -> dict[str, Any]:
    if c.landing_page_id:
        page = get_or_404(db, LandingPage, c.landing_page_id, "Landing page")
        if page.status != "published":
            raise Conflict("Publish the landing page first, so people who click the ad have somewhere to go")
        url = page_url(db, page, c)
    else:
        from growthos.models import BusinessProfile

        url = db.scalar(select(BusinessProfile.website)) or ""
        if not url:
            raise Invalid("This campaign needs a landing page or a website address")
    commit_budget(db, c, c.budget_total, f"launch:{a.id}")
    adapter = get_adapter(db, c.channel)
    start = now(db).date()
    spec = AdSpec(key=c.id.hex, name=c.name, daily_budget=float(c.daily_budget), total_budget=float(c.budget_total), start=start,
                  end=start + timedelta(days=int(c.audience["days"]) - 1), content=dict(c.content), audience=dict(c.audience), final_url=url)
    if c.channel == "meta_ads":
        from growthos.services import meta_ads

        spec.ad_sets = meta_ads.build(db, c)
    db.commit()  # the reservation must survive whatever happens at the provider
    try:
        c.provider_ref = adapter.launch(spec)
    except DomainError as failure:
        c.provider_ref = spec.refs.get("campaign")
        if c.provider_ref:  # half-built: make sure that what does exist cannot spend
            try:
                adapter.set_active(c.provider_ref, False)
            except DomainError as e:
                log.warning("could not pause the unfinished campaign %s: %s", c.id, e.code)
                failure.details["outcome_unknown"] = True  # it might be running, so its money stays reserved
        raise
    finally:
        if spec.ad_sets:
            meta_ads.save_refs(db, c, spec.refs)
    db.commit()
    return confirm_ads(db, c, adapter)


def confirm_ads(db: Session, c: Campaign, adapter: Any = None) -> dict[str, Any]:
    """Read the campaign back from the provider. Until it says it is live, neither do we."""
    adapter = adapter or get_adapter(db, c.channel)
    assert c.provider_ref
    if not adapter.is_live(c.provider_ref):
        return {"provider_ref": c.provider_ref, "confirmed": False, "note": "Created. Waiting for the provider to confirm it is live."}
    c.status, c.provider_confirmed_at, c.started_at = "active", now(db), c.started_at or now(db)
    activity(db, "campaign", f"{c.name} is live" + (" (simulated)" if c.simulated else ""), campaign_id=c.id)
    return {"provider_ref": c.provider_ref, "confirmed": True, "simulated": c.simulated}


def send_campaign_batch(db: Session, campaign_id: uuid.UUID) -> int:
    """Send queued emails and schedule their follow-ups. Safe to run repeatedly and concurrently."""
    from growthos.services.messaging import deliver

    c = get_or_404(db, Campaign, campaign_id, "Campaign")
    sent = 0
    if (start := send_at(c)) and start > now(db):
        return 0  # the regular sweep starts it when its time comes
    ids = list(db.scalars(select(Message.id).where(Message.campaign_id == c.id, Message.status == "queued").order_by(Message.at).limit(200)))
    for mid in ids:
        db.refresh(c)
        if c.status != "active":
            break
        msg = deliver(db, db.get_one(Message, mid))
        if msg.status == "queued":
            break  # paused, or daily cap reached
        if msg.status == "sent" and msg.lead_id:
            sent += 1
            lead = db.get_one(Lead, msg.lead_id)
            for i, step in enumerate(c.content.get("follow_ups", []), 1):
                schedule(db, lead_id=lead.id, channel="email", step=i, due_at=now(db) + timedelta(days=step["after_days"]), campaign_id=c.id,
                         subject=fill(step["subject"], lead), body=fill(step["body"], lead), conversation_id=msg.conversation_id)
        db.commit()
    return sent


def fill(template: str, lead: Lead) -> str:
    contact = next((x.name for x in lead.contacts if x.email == lead.email and x.name), "")
    own = "" if lead.type == "b2b" or lead.name in ("Unnamed enquiry", "Website visitor") else lead.name
    first = (contact or own).split(" ")[0] or "there"
    return template.replace("{name}", first).replace("{company}", lead.name)


def set_status(db: Session, c: Campaign, status: str, *, actor: str) -> None:
    allowed = {"active": {"paused", "completed", "cancelled"}, "paused": {"active", "completed", "cancelled"},
               "draft": {"cancelled"}, "pending_approval": {"cancelled"}, "failed": {"draft", "cancelled"}, "launching": {"cancelled"}}
    if status not in allowed.get(c.status, set()):
        raise Conflict(f"A {c.status.replace('_', ' ')} campaign cannot be changed to {status}")
    if status == "active":
        ensure_not_paused(db)
    if c.channel in ADS and c.provider_ref and status in ("paused", "active", "completed", "cancelled"):
        get_adapter(db, c.channel).set_active(c.provider_ref, status == "active")
    old, c.status = c.status, status
    if status in ("completed", "cancelled"):
        c.ended_at = now(db)
        db.execute(update(Message).where(Message.campaign_id == c.id, Message.status.in_(("draft", "queued"))).values(status="cancelled"))
        cancel_followups(db, None, f"Campaign {status}", campaign_id=c.id)
        if c.channel == "social":
            from growthos.services import social

            social.cancel_open(db, c.id)
        release_unspent(db, c)
        invalidate_approvals(db, c.id)
    audit(db, actor, "campaign.status", c, old=old, new=status)
    activity(db, "campaign", f"{c.name} {'resumed' if status == 'active' else status}", campaign_id=c.id, actor=actor)
    db.flush()


def sync_metrics(db: Session, c: Campaign) -> None:
    """Pull spend from the provider and stop the campaign if it has used its approved budget."""
    if c.channel not in ADS or not c.provider_ref or c.simulated:
        return
    adapter = get_adapter(db, c.channel)
    if c.status == "launching":
        confirm_ads(db, c, adapter)
    today = now(db).date()
    store_metrics(db, c, adapter.metrics(c.provider_ref, max(today - timedelta(days=7), (c.started_at or now(db)).date()), today))
    if c.channel == "meta_ads":
        from growthos.services import meta_ads

        meta_ads.sync(db, c, adapter)
    enforce_budget(db, c)


def store_metrics(db: Session, c: Campaign, rows: list[Any]) -> None:
    for m in rows:
        ins = insert(MetricDaily).values(org_id=org_of(db), campaign_id=c.id, day=m.day, impressions=m.impressions, clicks=m.clicks,
                                         spend=Decimal(str(m.spend)), reach=m.reach, engagements=m.engagements, source="simulated" if c.simulated else c.channel)
        db.execute(ins.on_conflict_do_update(index_elements=["campaign_id", "day"], set_={
            "impressions": ins.excluded.impressions, "clicks": ins.excluded.clicks, "spend": ins.excluded.spend, "reach": ins.excluded.reach, "engagements": ins.excluded.engagements}))
    db.flush()


def enforce_budget(db: Session, c: Campaign) -> None:
    if c.status == "active" and spent(db, c.id) >= c.budget_total:
        set_status(db, c, "completed", actor="budget guard")


def referral_link(db: Session, c: Campaign, lead_id: uuid.UUID | None) -> ReferralLink:
    if c.channel != "referral" or c.status != "active":
        raise Conflict("Launch the referral programme before creating links")
    existing = db.scalar(select(ReferralLink).where(ReferralLink.campaign_id == c.id, ReferralLink.referrer_lead_id == lead_id)) if lead_id else None
    if existing:
        return existing
    link = ReferralLink(org_id=org_of(db), code=secrets.token_urlsafe(6), campaign_id=c.id, referrer_lead_id=lead_id)
    db.add(link)
    db.flush()
    return link


