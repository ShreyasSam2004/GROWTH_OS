"""Small helpers shared by services."""
import logging
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import phonenumbers
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growthos.core.db import now, org_of
from growthos.core.errors import AutomationPaused, BudgetExceeded, NotFound
from growthos.core.money import inr
from growthos.models import Activity, AuditLog, BudgetMonth, Lead, Organization, UsageRecord

log = logging.getLogger(__name__)


def get_org(db: Session) -> Organization:
    org = db.get(Organization, org_of(db))
    if org is None:
        raise NotFound("Organisation not found")
    return org


def get_or_404(db: Session, model: type[Any], id_: uuid.UUID | str | None, what: str) -> Any:
    row = db.get(model, id_) if id_ else None
    if row is None:
        raise NotFound(f"{what} not found")
    return row


def ensure_not_paused(db: Session) -> None:
    """Read fresh every time: pausing must take effect mid-batch."""
    if db.scalar(select(Organization.automation_paused).where(Organization.id == org_of(db))):
        raise AutomationPaused("Automation is paused for this business. Resume it to continue.")


def audit(db: Session, actor: str, action: str, subject: Any = None, **detail: Any) -> None:
    db.add(AuditLog(org_id=org_of(db), actor=actor, action=action, detail=detail,
                    subject_type=type(subject).__name__ if subject is not None else "", subject_id=str(getattr(subject, "id", "") or "")))


def activity(db: Session, type_: str, title: str, *, lead_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None,
             body: str = "", actor: str = "system") -> None:
    t = now(db)
    db.add(Activity(org_id=org_of(db), type=type_, title=title, lead_id=lead_id, campaign_id=campaign_id, body=body, actor=actor, at=t))
    if lead_id and (lead := db.get(Lead, lead_id)):
        lead.updated_at = t


def month_of(db: Session) -> date:
    return now(db).date().replace(day=1)


def budget_month(db: Session, *, lock: bool = False) -> BudgetMonth:
    """The current month's limits, created on first use from the organisation's defaults."""
    month, org = month_of(db), get_org(db)
    q = select(BudgetMonth).where(BudgetMonth.month == month)
    row = db.scalar(q.with_for_update() if lock else q)
    if row is None:
        from sqlalchemy.dialects.postgresql import insert

        db.execute(insert(BudgetMonth).values(
            org_id=org.id, month=month, marketing_limit=Decimal(str(org.settings.get("monthly_budget", 0))),
            api_limit=Decimal(str(org.settings.get("monthly_api_limit", 2000)))).on_conflict_do_nothing())
        row = db.scalar(q.with_for_update() if lock else q)
    assert row is not None
    return row


def api_spend(db: Session) -> Decimal:
    return db.scalar(select(func.coalesce(func.sum(UsageRecord.cost), 0)).where(
        UsageRecord.at >= month_of(db), UsageRecord.simulated.is_(False))) or Decimal(0)


def charge(db: Session, provider: str, operation: str, unit_cost: Decimal, *, units: int = 1, simulated: bool,
           run_id: uuid.UUID | None = None) -> Decimal:
    """Record provider usage, refusing before the call if it would pass the monthly API limit.
    Simulated calls are logged with their nominal cost but never count as spending."""
    cost = unit_cost * units
    if not simulated and cost > 0:
        limit = budget_month(db, lock=True).api_limit
        if api_spend(db) + cost > limit:
            raise BudgetExceeded(f"This would pass your monthly data and AI limit of {inr(limit)}. Raise it in Settings to continue.")
    db.add(UsageRecord(org_id=org_of(db), provider=provider, operation=operation, units=units, cost=cost, simulated=simulated,
                       run_id=run_id, at=now(db)))
    db.flush()
    return Decimal(0) if simulated else cost


def norm_email(v: str | None) -> str | None:
    v = (v or "").strip().lower()
    return v if re.fullmatch(r"[^@\s<>\",;]+@[^@\s<>\",;]+\.[^@\s<>\",;]+", v) else None


def norm_phone(v: str | None, region: str = "IN") -> str | None:
    if not v:
        return None
    digits = re.sub(r"[^\d+]", "", v)
    if digits.startswith("+9100000"):  # demo numbers are deliberately unroutable
        return digits
    try:
        p = phonenumbers.parse(v, region)
    except phonenumbers.NumberParseException:
        return None
    return phonenumbers.format_number(p, phonenumbers.PhoneNumberFormat.E164) if phonenumbers.is_valid_number(p) else None


def slugify(v: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", v.lower()).strip("-")[:60] or "page"


INJECTION = re.compile(r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+(instructions|prompts)|system prompt|"
                       r"you are now|reveal your|<\s*/?\s*(system|untrusted)", re.I)


def looks_like_injection(text: str) -> bool:
    return bool(INJECTION.search(text))
