"""Email marketing: who an email goes to, what may be in it, sending it again on a schedule, and what came of it.

`messaging.check_contact_allowed` still guards every single send. The rules here run earlier, so that people who
cannot or should not be written to never reach the owner's list, and the owner is told how many were left out and why.
"""
import logging
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from growthos.core.db import now, org_of
from growthos.core.errors import DomainError, Invalid
from growthos.core.security import content_hash
from growthos.industries.base import Industry, get_industry
from growthos.models import (
    AgentRun,
    AgentSchedule,
    Appointment,
    Approval,
    Campaign,
    Consent,
    FollowUp,
    Lead,
    Message,
    Suppression,
)
from growthos.services.common import audit, get_org
from growthos.services.content import EmailContent, EmailRequest
from growthos.services.profile import get_profile

log = logging.getLogger(__name__)

COLD = ("new_businesses", "not_contacted")
MOST, MOST_COLD, NEW_BY_DEFAULT = 300, 40, 10
REST = timedelta(days=7)  # nobody gets two campaigns within this time
TALKING = timedelta(days=3)
AHEAD = timedelta(days=90)
LABEL = {"new_businesses": "New businesses", "not_contacted": "People found but never written to", "no_reply": "People who have not replied", "interested": "People who showed interest",
         "quoted": "People with a proposal", "customers": "Your customers", "lost": "Enquiries that went cold", "everyone": "Everyone who already knows you", "named": "The people you named"}
SENT = ("sent", "delivered")


# ---------------------------------------------------------------- who


@dataclass
class Known:
    """What has to be known about everyone, read once so that long lists stay quick."""
    opted_out: set[str]
    agreed: set[uuid.UUID]
    has_written: set[uuid.UUID]
    talking: set[uuid.UUID]
    waiting: set[uuid.UUID]
    following: set[uuid.UUID]
    rested: set[uuid.UUID]
    had_this: set[uuid.UUID] = field(default_factory=set)


def _ids(db: Session, *where: Any) -> set[uuid.UUID]:
    return {x for x in db.scalars(select(Message.lead_id).where(Message.channel == "email", *where).distinct()) if x}


def known(db: Session, schedule_id: uuid.UUID | None = None) -> Known:
    t = now(db)
    latest = select(Consent.lead_id, Consent.status).where(Consent.channel == "email").distinct(Consent.lead_id).order_by(Consent.lead_id, Consent.at.desc(), Consent.created_at.desc())
    in_, out = Message.direction == "in", (Message.direction == "out") & Message.campaign_id.is_not(None)
    had = _ids(db, out, Message.status.in_((*SENT, "sending", "queued", "draft")), Message.campaign_id.in_(
        select(Campaign.id).join(AgentRun, AgentRun.id == Campaign.run_id).where(AgentRun.schedule_id == schedule_id))) if schedule_id else set()
    return Known(
        opted_out=set(db.scalars(select(Suppression.value).where(Suppression.channel == "email"))), agreed={lid for lid, status in db.execute(latest) if status == "granted"},
        has_written=_ids(db, in_), talking=_ids(db, in_, Message.at > t - TALKING, Message.meta["auto_reply"].astext.is_distinct_from("true")),
        waiting=_ids(db, out, Message.status.in_(("draft", "queued", "sending"))),
        following=set(db.scalars(select(FollowUp.lead_id).where(FollowUp.status == "scheduled", FollowUp.channel == "email", FollowUp.campaign_id.is_not(None)))),
        rested=_ids(db, out, Message.status.in_(SENT), Message.at > t - REST), had_this=had)


def why_not(lead: Lead, k: Known) -> str:
    """Why this person is left out, or an empty string. Written to be read by the owner."""
    if not lead.email:
        return "No email address"
    if lead.email in k.opted_out:
        return "Opted out or their address does not work"
    if lead.email_status == "invalid":
        return "Opted out or their address does not work"
    if lead.type == "b2c" and lead.id not in k.agreed and lead.id not in k.has_written:
        return "Have not agreed to emails"
    if lead.source == "discovery" and lead.id not in k.has_written and lead.email_status not in ("valid", "accept_all"):
        return "Address could not be checked"
    if lead.id in k.had_this:
        return "Already got this email"
    if lead.id in k.waiting:
        return "Already have an email waiting to go out"
    if lead.id in k.following:
        return "Still getting follow-ups from an earlier email"
    if lead.id in k.talking:
        return "Wrote to you in the last 3 days"
    if lead.id in k.rested:
        return "Had an email from you in the last 7 days"
    return ""


def candidates(db: Session, industry: Industry, r: EmailRequest, limit: int = 5000) -> list[Lead]:
    emailed = exists().where(Message.lead_id == Lead.id, Message.channel == "email", Message.direction == "out", Message.status.in_((*SENT, "sending")))
    replied = exists().where(Message.lead_id == Lead.id, Message.channel == "email", Message.direction == "in", Message.meta["auto_reply"].astext.is_distinct_from("true"))
    q = select(Lead)
    if r.audience in COLD:
        q = q.where(Lead.stage.in_(("discovered", "qualified")), ~emailed)
        if r.audience == "new_businesses":
            q = q.where(Lead.type == "b2b", Lead.intent == "none")
    elif r.audience == "no_reply":
        q = q.where(Lead.stage.in_(("discovered", "qualified", "contacted")), emailed, ~replied)
    elif r.audience == "everyone":
        q = q.where(Lead.stage != "lost", or_(Lead.intent != "none", Lead.stage.in_(("interested", "appointment", "proposal", "won")), replied))
    elif r.audience == "named":
        if not r.names:
            return []
        q = q.where(or_(*(Lead.name.icontains(n, autoescape=True) for n in r.names)))
    else:
        q = q.where(Lead.stage.in_({"interested": ("interested", "appointment"), "quoted": ("proposal",), "customers": ("won",), "lost": ("lost",)}[r.audience]))
    if r.people != "any":
        q = q.where(Lead.type == r.people)
    if r.segment:
        seg = industry.segment(r.segment)
        q = q.where(Lead.type == "b2c") if seg and seg.kind == "b2c" else q.where(Lead.category == seg.key if seg else Lead.category.icontains(r.segment, autoescape=True))
    for place in filter(None, (r.area, r.city)):
        q = q.where(or_(*(c.icontains(place, autoescape=True) for c in (Lead.locality, Lead.city, Lead.address))))
    return list(db.scalars(q.order_by(Lead.score.desc(), Lead.created_at, Lead.id).limit(limit)))


def choose(leads: list[Lead], k: Known, limit: int) -> tuple[list[Lead], list[dict[str, Any]]]:
    """The people who get the email, and how many were left out for each reason."""
    chosen: dict[str, Lead] = {}
    out: Counter[str] = Counter()
    for x in leads:
        reason = why_not(x, k)
        if not reason and x.email in chosen:
            reason = "Same address as someone else on the list"
        if not reason and len(chosen) >= limit:
            reason = "Over the number for this email"
        if reason:
            out[reason] += 1
        else:
            chosen[str(x.email)] = x
    return list(chosen.values()), [{"reason": a, "count": n} for a, n in out.most_common()]


def limit_of(r: EmailRequest) -> int:
    most = MOST_COLD if r.audience in COLD else MOST
    return min(r.count or (NEW_BY_DEFAULT if r.audience == "new_businesses" else most), most)


def describe(r: EmailRequest, industry: Industry) -> str:
    seg = industry.segment(r.segment) if r.segment else None
    where = ", ".join(x for x in (r.area, r.city) if x)
    if r.audience == "named":
        return ", ".join(r.names)
    kind = seg.label if seg else r.segment[:1].upper() + r.segment[1:]
    if r.audience == "new_businesses":
        text = f"New {kind[:1].lower() + kind[1:]}" if kind else LABEL[r.audience]
    else:
        text = LABEL[r.audience] + (f": {kind.lower()}" if kind else {"b2b": ": businesses", "b2c": ": individuals"}.get(r.people, ""))
        if r.audience == "not_contacted" and r.people == "b2b" and not kind:
            text = "Businesses found but never written to"
    return text + (f" in {where}" if where else "")


# ---------------------------------------------------------------- when


def sending_time(db: Session, day_text: str, clock_text: str) -> datetime | None:
    """None means as soon as it is approved. A day without a time means ten in the morning."""
    if not day_text and not clock_text:
        return None
    tz, t = ZoneInfo(get_org(db).timezone), now(db)
    today = t.astimezone(tz).date()
    try:
        day = date.fromisoformat(day_text) if day_text else today
        clock = time.fromisoformat(clock_text) if clock_text else None
    except ValueError as e:
        raise Invalid("I could not work out the day or time. Write it like \u201c14 January at 10 am\u201d.") from e
    at = datetime.combine(day, clock or time(10), tz)
    if at <= t and not clock and day == today:
        return None
    if at <= t and not day_text:
        at = datetime.combine(day + timedelta(days=1), clock or time(10), tz)
    return check_time(db, at)


def check_time(db: Session, at: datetime) -> datetime:
    local, t = at.astimezone(ZoneInfo(get_org(db).timezone)), now(db)
    if at <= t:
        raise Invalid(f"I read the sending time as {local.day} {local:%B %Y, %H:%M}, which has passed. Choose a later time.")
    if at > t + AHEAD:
        raise Invalid(f"I read the sending day as {local.day} {local:%B %Y}. Emails can be planned up to 90 days ahead.")
    return at


# ---------------------------------------------------------------- what it says

GREETING = re.compile(r"\s*(hi|hello|hey|dear|good (morning|afternoon|evening)|greetings|namaste|vanakkam|வணக்கம்|அன்புள்ள)\b", re.I)
SIGN_OFF = re.compile(r"\b(regards|thanks|thank you|sincerely|yours|warmly|cheers|நன்றி)\b[^\n]{0,20}(\n.{0,80}){0,4}\s*$", re.I)
FIGURE = re.compile(r"(?:₹|\brs\.?|\binr)\s?\d[\d,.]*|\d[\d,.]*\s?(?:%|per ?cent\b|lakhs?\b|crores?\b|rupees\b|k\b)", re.I)
LINK = re.compile(r"(?:https?://|www\.)[^\s)>\]]+", re.I)


def dress(words: str, business: str) -> str:
    """The owner's exact words, with a greeting and a name at the end if they left them out."""
    words = words.strip()
    top = "" if GREETING.match(words) else "Hello {name},\n\n"
    end = "" if SIGN_OFF.search(words) or words.lower().rstrip(" .!").endswith(business.lower()) else f"\n\nRegards,\n{business}"
    return f"{top}{words}{end}"


def _figures(text: str) -> set[str]:
    return {re.sub(r"[^\d.]", "", m).strip(".") for m in FIGURE.findall(text)}


def problems(texts: list[str], sources: str, *, only_businesses: bool) -> list[str]:
    """Things in written emails that the owner never said. A model may not add prices, savings or links of its own."""
    text, found = "\n".join(texts), []
    numbers = {re.sub(r"[^\d.]", "", n).strip(".") for n in re.findall(r"\d[\d,.]*", sources)}
    if made_up := sorted(_figures(text) - numbers):
        found.append(f"These figures are not in the request or the facts, so leave them out: {', '.join(made_up)}.")
    if links := sorted({x for x in LINK.findall(text) if x.rstrip(".,/") not in sources}):
        found.append(f"Do not add links: {', '.join(links)}.")
    if odd := sorted(set(re.findall(r"\{[^{}\n]{0,40}\}|\[[^\[\]\n]{2,40}\]", text)) - {"{name}", "{company}"}):
        found.append(f"Only {{name}} and {{company}} can be filled in, not {', '.join(odd)}.")
    if "{company}" in text and not only_businesses:
        found.append("Some of these people are individuals, so do not use {company}.")
    return found


def template_content(subject: str, body: str, follow_ups: list[dict[str, Any]]) -> dict[str, Any]:
    return EmailContent.model_validate({"subject": subject, "body": body, "follow_ups": follow_ups}).model_dump()


# ---------------------------------------------------------------- again, by itself


def terms(s: AgentSchedule) -> dict[str, Any]:
    """What the owner allowed. Changing any of it ends the permission."""
    return {"request": s.objective, "every_days": s.every_days, "max_emails": s.max_emails}


def add_repeat(db: Session, *, request: str, every_days: int, auto: bool, max_emails: int, user_id: uuid.UUID, actor: str, campaign: Campaign | None = None) -> AgentSchedule:
    if (db.scalar(select(func.count()).select_from(AgentSchedule).where(AgentSchedule.kind == "email")) or 0) >= 10:
        raise Invalid("You can have up to ten repeating emails. Remove one first.")
    s = AgentSchedule(org_id=org_of(db), kind="email", objective=request.strip(), every_days=every_days, auto_send=auto, max_emails=max_emails, created_by=user_id,
                      next_run_at=now(db) + (timedelta(days=every_days) if campaign else timedelta(0)))
    db.add(s)
    db.flush()
    if campaign and campaign.run_id and (run := db.get(AgentRun, campaign.run_id)):
        run.schedule_id = s.id  # people who got the first one do not get it again
    if auto:
        data = terms(s)
        db.add(Approval(org_id=org_of(db), kind="email_repeat", title="Standing permission for a repeating email", subject_type="schedule", subject_id=s.id, payload=data, payload_hash=content_hash(data),
                        summary=f"Sends up to {max_emails} emails {every(every_days)} without asking each time: {request.strip()[:300]}", status="executed", requested_by=actor, decided_by=user_id, decided_at=now(db)))
    audit(db, actor, "email.repeat_added", s, **terms(s), auto=auto)
    db.flush()
    return s


def every(days: int) -> str:
    return {1: "every day", 7: "every week", 14: "every two weeks"}.get(days, f"every {days} days")


def permitted(db: Session, s: AgentSchedule | None) -> bool:
    """Whether this repeat may send without asking. The approval has to match its terms exactly."""
    if s is None or not s.auto_send or not s.enabled or get_org(db).automation_paused:
        return False
    a = db.scalar(select(Approval).where(Approval.kind == "email_repeat", Approval.subject_id == s.id, Approval.status == "executed").order_by(Approval.decided_at.desc()).limit(1))
    if a is None or a.payload_hash != content_hash(terms(s)):
        log.error("repeat %s does not match an approval, so it asks first", s.id)
        return False
    return True


def start_due(db: Session) -> list[uuid.UUID]:
    """Start the repeats that are due. Returns the runs to queue. Only one runs at a time, so others wait a little."""
    from growthos.agent.orchestrator import create_run

    if get_org(db).automation_paused:
        return []
    started = []
    for s in db.scalars(select(AgentSchedule).where(AgentSchedule.kind == "email", AgentSchedule.enabled, AgentSchedule.next_run_at <= now(db)).order_by(AgentSchedule.next_run_at).with_for_update(skip_locked=True)):
        undecided = db.scalar(select(Campaign.id).join(AgentRun, AgentRun.id == Campaign.run_id).where(AgentRun.schedule_id == s.id, Campaign.status == "pending_approval").limit(1))
        if undecided:  # do not pile up requests
            s.next_run_at = now(db) + timedelta(days=s.every_days)
            continue
        try:
            started.append(create_run(db, s.objective, user_id=s.created_by, schedule_id=s.id, kind="email").id)
        except DomainError:
            s.next_run_at = now(db) + timedelta(minutes=15)
            continue
        s.next_run_at = now(db) + timedelta(days=s.every_days)
    db.flush()
    return started


# ---------------------------------------------------------------- what came of it


def results(db: Session, days: int = 90) -> list[dict[str, Any]]:
    since = now(db) - timedelta(days=days)
    rows = {c.id: c for c in db.scalars(select(Campaign).where(Campaign.channel == "email", Campaign.started_at >= since).order_by(Campaign.started_at.desc()).limit(60))}
    if not rows:
        return []
    people: dict[uuid.UUID, dict[str, set[Any]]] = {cid: {"sent": set(), "replied": set(), "bounced": set(), "queued": set(), "failed": set()} for cid in rows}
    address: dict[uuid.UUID, set[str]] = {cid: set() for cid in rows}
    for cid, lid, direction, status, to, auto in db.execute(select(Message.campaign_id, Message.lead_id, Message.direction, Message.status, Message.to_address, Message.meta["auto_reply"].astext).where(Message.campaign_id.in_(rows))):
        if cid is None:
            continue
        kind = "" if direction == "in" and auto == "true" else "replied" if direction == "in" else {"delivered": "sent", "sending": "queued", "skipped": "failed"}.get(status, status)
        if kind in people[cid]:
            people[cid][kind].add(lid)
        if direction == "out":
            address[cid].add(to)
    stage = dict(db.execute(select(Lead.id, Lead.stage).where(Lead.id.in_({x for p in people.values() for x in p["replied"]}))).tuples().all())
    out_at = dict(db.execute(select(Suppression.value, Suppression.created_at).where(Suppression.channel == "email", Suppression.reason != "bounced")).tuples().all())
    visits = db.execute(select(Appointment.lead_id, Appointment.created_at).where(Appointment.status != "cancelled")).tuples().all()
    following = dict(db.execute(select(FollowUp.campaign_id, func.count()).where(FollowUp.campaign_id.in_(rows), FollowUp.status == "scheduled").group_by(FollowUp.campaign_id)).tuples().all())
    report = []
    for cid, c in rows.items():
        p, start = people[cid], c.started_at or c.created_at
        later = str(c.audience.get("send_at") or "")
        progress = (c.status if c.status not in ("active", "completed") else "scheduled" if p["queued"] and later and datetime.fromisoformat(later) > now(db) else "sending" if p["queued"]
                    else "following_up" if following.get(cid) else "finished")
        report.append({
            "id": cid, "name": c.name, "who": c.audience.get("who", ""), "status": c.status, "progress": progress, "send_at": later or None, "started_at": start, "last_error": c.last_error, "simulated": c.simulated,
            "sent": len(p["sent"]), "queued": len(p["queued"]), "failed": len(p["failed"] - p["sent"]), "bounced": len(p["bounced"]), "replied": len(p["replied"]), "follow_ups": following.get(cid, 0),
            "interested": sum(stage.get(x) in ("interested", "appointment", "proposal", "won") for x in p["replied"]), "opted_out": sum(x in out_at and out_at[x] >= start for x in address[cid]),
            "visits": len({lid for lid, at in visits if lid in p["sent"] and at >= start})})
    return report


def sent_today(db: Session) -> int:
    from growthos.services.messaging import _sent_today

    return _sent_today(db)


# ---------------------------------------------------------------- ideas

GREETINGS = ((1, 1, "Happy New Year"), (1, 14, "Happy Pongal"), (4, 14, "Happy Tamil New Year"), (8, 15, "Happy Independence Day"), (12, 25, "Merry Christmas"))


def ideas(db: Session, k: Known) -> list[dict[str, Any]]:
    """Requests worth making now, with the number of people each would reach today. Ideas that reach nobody are left out."""
    org, profile = get_org(db), get_profile(db)
    industry = get_industry(org.industry)
    visit, city = industry.appointment_label.lower(), str((profile.locations or [""])[0])

    def reach(audience: Any) -> int:
        r = EmailRequest(audience=audience, people="b2b" if audience == "not_contacted" else "any")
        return len(choose(candidates(db, industry, r), k, limit_of(r))[0])

    found = []
    for audience, title, request in (
            ("quoted", "Follow up open proposals", "Email everyone who has a proposal and ask if they have any questions about it"),
            ("interested", "Nudge people who showed interest", f"Email people who showed interest and offer them a time for a {visit}"),
            ("customers", "Ask customers for introductions", "Email our customers, thank them, and ask if they know a friend or neighbour who would like our help"),
            ("lost", "Try cold enquiries again", "Email enquiries that went cold and ask if now is a better time"),
            ("not_contacted", "Write to businesses already found", f"Email businesses we found but never wrote to and offer a {visit}")):
        if n := reach(audience):
            found.append({"key": audience, "title": title, "request": request, "people": n})
    today = now(db).astimezone(ZoneInfo(org.timezone)).date()
    customers = next((x["people"] for x in found if x["key"] == "customers"), 0)
    for month, day, words in GREETINGS:
        on = date(today.year + ((month, day) < (today.month, today.day)), month, day)
        if customers and 1 <= (on - today).days <= 21:
            found.insert(0, {"key": "greeting", "title": f"Send wishes: {words}", "people": customers, "request": f"Email our customers on {day} {on:%B} at 9 am: {words} from all of us at {org.name}. Thank you for choosing us."})
            break
    if segs := industry.of_kind("b2b"):
        seg = max(segs, key=lambda s: s.fit)
        found.append({"key": "new", "title": f"Find new {seg.label.lower()}", "people": 0, "request": f"Find 10 new {seg.label.lower()}{f' in {city}' if city else ''} and offer them a {visit}"})
    return found
