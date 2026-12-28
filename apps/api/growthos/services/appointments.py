"""Availability and booking. The database exclusion constraint is the final word on conflicts."""
import uuid
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from growthos.adapters.registry import get_adapter, is_connected
from growthos.core.db import now, org_of
from growthos.core.errors import Conflict, DomainError, Invalid
from growthos.industries.base import get_industry
from growthos.models import Appointment, Lead
from growthos.services.common import activity, get_org
from growthos.services.followups import cancel_followups
from growthos.services.leads import move_stage

DEFAULT_HOURS = {"days": [0, 1, 2, 3, 4, 5], "start": "10:00", "end": "18:00", "notice_hours": 4, "horizon_days": 14}


def _hours(db: Session) -> dict[str, Any]:
    return {**DEFAULT_HOURS, **(get_org(db).settings.get("hours") or {})}


def _busy(db: Session, start: datetime, end: datetime, resource: str) -> list[tuple[datetime, datetime]]:
    rows = db.execute(select(Appointment.starts_at, Appointment.ends_at).where(
        Appointment.status == "booked", Appointment.resource == resource, Appointment.starts_at < end, Appointment.ends_at > start))
    out = [(r[0], r[1]) for r in rows]
    if is_connected(db, "google_calendar"):
        out += get_adapter(db, "google_calendar").busy(start, end)
    return out


def available_slots(db: Session, *, days: int = 7, limit: int = 60, resource: str = "default") -> list[dict[str, Any]]:
    org, h = get_org(db), _hours(db)
    tz, length = ZoneInfo(org.timezone), timedelta(minutes=get_industry(org.industry).appointment_minutes)
    earliest = now(db) + timedelta(hours=float(h["notice_hours"]))
    first = earliest.astimezone(tz).date()
    span = min(days, int(h["horizon_days"]))
    busy = _busy(db, earliest, earliest + timedelta(days=span + 1), resource)
    slots: list[dict[str, Any]] = []
    for d in range(span + 1):
        day = first + timedelta(days=d)
        if day.weekday() not in h["days"]:
            continue
        t = datetime.combine(day, time.fromisoformat(h["start"]), tz)
        close = datetime.combine(day, time.fromisoformat(h["end"]), tz)
        while t + length <= close:
            if t >= earliest and not any(t < b and t + length > a for a, b in busy):
                slots.append({"start": t.isoformat(), "label": t.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")})
                if len(slots) >= limit:
                    return slots
            t += timedelta(hours=1)
    return slots


def book(db: Session, lead: Lead, start: datetime, *, key: str, by: str = "ai", notes: str = "", resource: str = "default") -> Appointment:
    """Book a slot. Retrying with the same key returns the same appointment."""
    if existing := db.scalar(select(Appointment).where(Appointment.idempotency_key == key)):
        return existing
    if start.tzinfo is None:
        raise Invalid("The start time needs a time zone")
    if db.scalar(select(Appointment.id).where(Appointment.lead_id == lead.id, Appointment.status == "booked", Appointment.starts_at > now(db)).limit(1)):
        raise Conflict("This customer already has an upcoming appointment")
    org = get_org(db)
    industry = get_industry(org.industry)
    end = start + timedelta(minutes=industry.appointment_minutes)
    if by != "human":
        offered = {datetime.fromisoformat(s["start"]) for s in available_slots(db, days=int(_hours(db)["horizon_days"]), limit=500, resource=resource)}
        if start not in offered:
            raise Conflict("That time is no longer available")
    elif start < now(db):
        raise Invalid("Choose a time in the future")
    appt = Appointment(org_id=org_of(db), lead_id=lead.id, resource=resource, starts_at=start, ends_at=end, kind=industry.appointment_label,
                       booked_by=by, notes=notes, idempotency_key=key, created_at=now(db))
    try:
        with db.begin_nested():
            db.add(appt)
            db.flush()
    except IntegrityError as e:
        if existing := db.scalar(select(Appointment).where(Appointment.idempotency_key == key)):
            return existing
        raise Conflict("That time was just taken. Choose another slot.") from e
    cancel_followups(db, lead.id, "Appointment booked")
    lead.intent = "stated"
    local = start.astimezone(ZoneInfo(org.timezone))
    activity(db, "appointment", f"{industry.appointment_label} booked for {local:%a %d %b, %I:%M %p}", lead_id=lead.id, actor=by)
    move_stage(db, lead, "appointment", forward_only=True)
    sync_calendar(db, appt)
    return appt


def sync_calendar(db: Session, appt: Appointment) -> None:
    """Best effort: the booking stands even if the calendar is unreachable, and the hourly job retries."""
    if not is_connected(db, "google_calendar"):
        appt.calendar_status = "not_connected"
        return
    lead = db.get(Lead, appt.lead_id)
    try:
        cal = get_adapter(db, "google_calendar")
        if appt.status == "cancelled":
            if appt.calendar_event_id:
                cal.cancel(appt.calendar_event_id)
            appt.calendar_status = "removed"
        else:
            appt.calendar_event_id = cal.create(appt.id.hex, f"{appt.kind}: {lead.name if lead else ''}", appt.starts_at, appt.ends_at, appt.notes)
            appt.calendar_status = "simulated" if cal.simulated else "synced"
    except DomainError as e:
        appt.calendar_status = "failed"
        activity(db, "calendar", "Could not update Google Calendar. Will retry.", lead_id=appt.lead_id, body=e.message)
    db.flush()


def cancel(db: Session, appt: Appointment, *, actor: str) -> None:
    if appt.status != "booked":
        raise Conflict("Only upcoming appointments can be cancelled")
    appt.status = "cancelled"
    activity(db, "appointment", "Appointment cancelled", lead_id=appt.lead_id, actor=actor)
    sync_calendar(db, appt)


def new_key() -> str:
    return f"manual:{uuid.uuid4()}"
