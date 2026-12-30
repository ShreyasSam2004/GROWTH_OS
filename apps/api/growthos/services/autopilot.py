"""What the agent may do on Facebook and Instagram without asking each time.

The owner gives a standing permission with limits. It is stored as an approval bound to its exact terms, and
every action here first checks that the terms in force are the ones that were approved. If they do not match,
nothing happens.

Money rules, in the order they protect the owner:
* The audiences' budgets in a campaign never add up to more than the campaign's approved total.
* Budget moved between audiences is taken from one before it is given to the other.
* Raising a campaign's total needs `scale` to be on, stays inside a monthly allowance and the monthly marketing
  budget, and is reserved in the ledger before Meta is asked.
* If Meta's answer is lost, the money counts as spent.
"""
import logging
import uuid
from datetime import timedelta
from decimal import ROUND_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from growthos.adapters.registry import get_adapter, is_connected, org_mode
from growthos.agent.llm import get_llm
from growthos.core.db import now, org_of
from growthos.core.errors import DomainError, ProviderError
from growthos.core.money import inr
from growthos.core.security import content_hash
from growthos.models import Ad, AdChange, AdSet, Approval, BudgetEntry, Campaign, MarketArea
from growthos.services import campaigns as camp
from growthos.services import meta_ads, social
from growthos.services.analytics import MIN_RESULTS, compare_rates
from growthos.services.common import activity, audit, budget_month, charge, get_org, month_of
from growthos.services.profile import business_context

log = logging.getLogger(__name__)

CHECK_EVERY = timedelta(hours=20)  # one look at each campaign a day, so every change has time to show its effect
RAISE_EVERY = timedelta(days=3)
LEAST_MOVE = Decimal(100)
THEMES = ("Answer the questions customers ask most", "Show how the work is done, step by step", "Help people choose well", "What to expect on the first visit", "Useful local advice for this month")


class Policy(BaseModel):
    """The terms of the standing permission."""
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    publish: Literal["ask", "auto"] = "ask"
    posts_per_week: int = Field(default=4, ge=0, le=14)
    reels: bool = True
    platforms: list[Literal["facebook", "instagram"]] = Field(default=["facebook", "instagram"], min_length=1, max_length=2)
    pause_ads: bool = True
    shift_budget: bool = True
    scale: bool = False
    scale_limit: Decimal = Field(default=Decimal(0), ge=0, le=10**8, description="Most that may be added to campaigns in one month")
    scale_step: int = Field(default=20, ge=5, le=20, description="Largest single increase, as a percentage")
    target_cpl: Decimal | None = Field(default=None, gt=0, le=10**6, description="What a lead may cost")
    draft_campaigns: bool = True

    @model_validator(mode="after")
    def _limits(self) -> "Policy":
        if self.scale and (self.scale_limit <= 0 or self.target_cpl is None):
            raise ValueError("To let successful campaigns grow, set a monthly limit for increases and the most a lead may cost")
        return self


def terms(p: Policy) -> dict[str, Any]:
    return p.model_dump(mode="json")


def save_policy(db: Session, p: Policy, *, user_id: uuid.UUID, actor: str) -> None:
    """Saving is the approval, so only people who may approve spending can call this."""
    data, org = terms(p), get_org(db)
    org.settings = {**org.settings, "autopilot": data}
    db.add(Approval(org_id=org.id, kind="autopilot", title="Standing permission for Facebook and Instagram" if p.enabled else "Turned off the standing permission for Facebook and Instagram",
                    summary=describe(p), subject_type="organization", subject_id=org.id, payload=data, payload_hash=content_hash(data), amount=p.scale_limit if p.enabled and p.scale else Decimal(0),
                    status="executed", requested_by=actor, decided_by=user_id, decided_at=now(db)))
    audit(db, actor, "autopilot.updated", None, **data)
    db.flush()


def describe(p: Policy) -> str:
    if not p.enabled:
        return "The agent asks before every post and every change."
    parts = [f"{'Publish' if p.publish == 'auto' else 'Prepare'} up to {p.posts_per_week} posts a week" + ("" if p.publish == "auto" else " and ask before publishing")] if p.posts_per_week else []
    parts += ["pause weak adverts"] if p.pause_ads else []
    parts += ["move budget between approved audiences"] if p.shift_budget else []
    parts += [f"raise successful campaigns by up to {p.scale_step}% at a time and {inr(p.scale_limit)} a month in total, while a lead costs {inr(p.target_cpl or 0)} or less"] if p.scale else []
    parts += ["draft new campaigns for your approval"] if p.draft_campaigns else []
    out = "; ".join(parts) or "No automatic work"
    return out[0].upper() + out[1:] + "."


def saved_policy(db: Session) -> Policy:
    try:
        return Policy.model_validate(get_org(db).settings.get("autopilot") or {})
    except ValidationError:
        return Policy()


def permission(db: Session) -> tuple[Policy, Approval] | None:
    """The permission in force, or None. Settings that differ from what was approved count as no permission."""
    p = saved_policy(db)
    if not p.enabled or get_org(db).automation_paused:
        return None
    a = db.scalar(select(Approval).where(Approval.kind == "autopilot", Approval.status == "executed").order_by(Approval.decided_at.desc(), Approval.created_at.desc()).limit(1))
    if a is None or a.payload_hash != content_hash(terms(p)):
        log.error("the autopilot settings of %s do not match an approval, so nothing was done", org_of(db))
        return None
    return p, a


def scaled_this_month(db: Session) -> Decimal:
    return db.scalar(select(func.coalesce(func.sum(BudgetEntry.amount), 0)).where(BudgetEntry.month == month_of(db), BudgetEntry.kind == "commit", BudgetEntry.note == "autoscale")) or Decimal(0)


# ---------------------------------------------------------------- tuning live campaigns


def _record(db: Session, c: Campaign, kind: str, title: str, reason: str, evidence: list[tuple[str, str]], amount: Decimal = Decimal(0)) -> None:
    db.add(AdChange(org_id=org_of(db), campaign_id=c.id, kind=kind, title=title, reason=reason, evidence=[{"label": k, "value": v} for k, v in evidence], amount=amount, at=now(db)))
    activity(db, "campaign", title, body=reason, campaign_id=c.id, actor="autopilot")
    audit(db, "autopilot", f"ads.{kind}", c, title=title, reason=reason, amount=str(amount))
    db.flush()


def _cost(row: dict[str, Any]) -> str:
    return f"{inr(row['cost_per_lead'])} a lead" if row["cost_per_lead"] else f"{inr(row['spend'])} spent, no leads"


def tune(db: Session, c: Campaign, p: Policy) -> int:
    """Look at one live campaign and make at most a few careful changes. Returns how many were made."""
    t = now(db)
    claimed = db.execute(update(Campaign).where(Campaign.id == c.id, Campaign.status == "active", or_(Campaign.optimised_at.is_(None), Campaign.optimised_at < t - CHECK_EVERY))
                         .values(optimised_at=t).returning(Campaign.id)).scalar()
    db.commit()
    if claimed is None or not c.provider_ref:
        return 0
    api = get_adapter(db, "meta_ads")
    sets = meta_ads.performance(db, c)
    leads, spend = sum(s["leads"] for s in sets), sum(s["spend"] for s in sets)
    usual = float(p.target_cpl) if p.target_cpl else spend / leads if leads else 0
    if not usual:
        return 0  # nothing to compare with yet
    done = 0
    if p.pause_ads:
        done += sum(_pause_weak_ad(db, c, api, s, usual) for s in sets if s["status"] == "active")
    moved = _rebalance(db, c, api, sets, usual) if p.shift_budget else 0
    if not moved and p.scale:
        moved = _raise(db, c, api, sets, p)
    return done + moved


def _pause_weak_ad(db: Session, c: Campaign, api: Any, s: dict[str, Any], usual: float) -> int:
    """Stop the weakest advert in an audience when the evidence is clear. One always stays on."""
    live = [a for a in s["ads"] if a["status"] == "active"]
    proven = [a for a in live if a["leads"] >= 2]
    if len(live) < 2 or not proven:
        return 0
    best = min(proven, key=lambda a: a["cost_per_lead"] or 0)
    clicked = max(live, key=lambda a: a["ctr"] or 0)
    weak: list[tuple[float, dict[str, Any], str, dict[str, Any]]] = []
    for a in live:
        if a is best:
            continue
        if a["leads"] == 0 and a["spend"] >= max(300, 2 * usual):
            weak.append((a["spend"], a, f"It has used {inr(a['spend'])} without a lead, while a lead usually costs {inr(usual)}.", best))
        elif a["leads"] and best["cost_per_lead"] and a["cost_per_lead"] >= 2 * best["cost_per_lead"] and compare_rates(best["leads"], best["impressions"], a["leads"], a["impressions"]) < .1:
            weak.append((a["spend"], a, f"Its leads cost {inr(a['cost_per_lead'])} each, at least twice as much as the best advert here.", best))
        elif a is not clicked and min(a["impressions"], clicked["impressions"]) >= 2000 and (a["ctr"] or 0) <= .5 * (clicked["ctr"] or 0) and a["leads"] < best["leads"] \
                and compare_rates(clicked["clicks"], clicked["impressions"], a["clicks"], a["impressions"]) < .05:
            weak.append((a["spend"], a, "People who see it click less than half as often as on the best advert here.", clicked))
    if not weak:
        return 0
    _, a, reason, against = max(weak, key=lambda w: w[0])
    row = db.get_one(Ad, uuid.UUID(a["id"]))
    if not row.provider_ref:
        return 0
    api.set_active(row.provider_ref, False)
    row.status = a["status"] = "paused"
    _record(db, c, "pause_ad", f"Paused the advert \u201c{a['name']}\u201d for {s['name']}", reason,
            [(a["name"], f"{_cost(a)}, {a['clicks']} clicks from {a['impressions']:,} views"), (against["name"], f"{_cost(against)}, {against['clicks']} clicks from {against['impressions']:,} views")])
    db.commit()
    return 1


def _within_total(db: Session, c: Campaign) -> None:
    db.flush()
    total = db.scalar(select(func.sum(AdSet.budget)).where(AdSet.campaign_id == c.id)) or Decimal(0)
    if total > c.budget_total:
        raise DomainError("The audiences' budgets would pass the approved total, so nothing was changed")


def _uncertain(e: ProviderError) -> bool:
    status = int(e.details.get("http_status") or 0)
    return bool(e.details.get("outcome_unknown")) or status >= 500 or (e.retryable and status != 429)


def _move(db: Session, c: Campaign, api: Any, source: AdSet, target: AdSet, wanted: Decimal, used: Decimal) -> Decimal:
    """Take budget from one audience, then give it to another. Meta needs a tenth more than what is already spent
    to stay behind."""
    floor = (used * Decimal("1.1")).quantize(Decimal(1), ROUND_UP)
    lower = max(source.budget - wanted, floor)
    amount = source.budget - lower
    if amount < LEAST_MOVE or not source.provider_ref or not target.provider_ref:
        return Decimal(0)
    api.set_ad_set_budget(source.provider_ref, float(lower))
    source.budget = lower
    db.commit()
    try:
        api.set_ad_set_budget(target.provider_ref, float(target.budget + amount))
    except ProviderError as e:
        if not _uncertain(e):
            activity(db, "error", f"{inr(amount)} was taken from {source.name} but could not be added to {target.name}", body=e.message, campaign_id=c.id, actor="autopilot")
            db.commit()
            return Decimal(0)
    target.budget += amount
    _within_total(db, c)
    return amount


def _rebalance(db: Session, c: Campaign, api: Any, sets: list[dict[str, Any]], usual: float) -> int:
    live = [s for s in sets if s["status"] == "active"]
    proven = [s for s in live if s["leads"] >= 3]
    if len(live) < 2 or not proven:
        return 0
    best = min(proven, key=lambda s: s["cost_per_lead"] or 0)
    others = [s for s in live if s is not best and s["spend"] > 0]
    if not others:
        return 0
    worst = max(others, key=lambda s: s["cost_per_lead"] or (s["spend"] * 10 if s["spend"] >= usual else 0))
    source, target = db.get_one(AdSet, uuid.UUID(worst["id"])), db.get_one(AdSet, uuid.UUID(best["id"]))
    ratio = worst["cost_per_lead"] / best["cost_per_lead"] if worst["cost_per_lead"] and best["cost_per_lead"] else None
    chance = compare_rates(best["leads"], best["clicks"], worst["leads"], worst["clicks"])
    evidence = [(best["name"], f"{_cost(best)}, {best['leads']} leads"), (worst["name"], f"{_cost(worst)}, {worst['leads']} leads")]
    used = Decimal(str(worst["spend"]))
    if (worst["leads"] == 0 and worst["spend"] >= 3 * usual) or (ratio and ratio >= 2.5 and chance < .1):
        if not source.provider_ref:
            return 0
        api.set_active(source.provider_ref, False)
        source.status = worst["status"] = "paused"
        db.commit()
        amount = _move(db, c, api, source, target, source.budget, used)
        _record(db, c, "pause_audience", f"Paused the audience {worst['name']}" + (f" and moved {inr(amount)} to {best['name']}" if amount else ""),
                f"Its leads cost far more than those from {best['name']}." if ratio else f"It has used {inr(worst['spend'])} without a lead.", evidence, amount)
        db.commit()
        return 1
    if ratio and ratio >= 1.5 and chance < .2:
        amount = _move(db, c, api, source, target, ((source.budget - used) * Decimal("0.2")).quantize(Decimal(1)), used)
        if amount:
            _record(db, c, "move_budget", f"Moved {inr(amount)} from {worst['name']} to {best['name']}",
                    f"A lead costs {inr(best['cost_per_lead'])} in {best['name']} and {inr(worst['cost_per_lead'])} in {worst['name']}. The numbers are still small, so this is a cautious step.", evidence, amount)
            db.commit()
            return 1
    return 0


def _raise(db: Session, c: Campaign, api: Any, sets: list[dict[str, Any]], p: Policy) -> int:
    """Give a campaign that meets the owner's target a little more, inside every limit."""
    t = now(db)
    live = [s for s in sets if s["status"] == "active" and s["leads"]]
    leads, spend = sum(s["leads"] for s in sets), sum(s["spend"] for s in sets)
    days, gone = int(c.audience["days"]), (t - (c.started_at or t)).days
    if not live or p.target_cpl is None or leads < MIN_RESULTS or spend / leads > float(p.target_cpl) or days - gone < 3 or spend < .6 * float(c.daily_budget) * max(1, gone):
        return 0
    if db.scalar(select(AdChange.id).where(AdChange.campaign_id == c.id, AdChange.kind == "raise_budget", AdChange.at > t - RAISE_EVERY).limit(1)):
        return 0
    free = budget_month(db).marketing_limit - camp.committed(db)
    step = min(c.budget_total * p.scale_step / 100, p.scale_limit - scaled_this_month(db), free)
    step = Decimal(int(step // 10) * 10)
    best = db.get_one(AdSet, uuid.UUID(min(live, key=lambda s: s["cost_per_lead"] or 0)["id"]))
    if step < 200 or not best.provider_ref:
        return 0
    key = f"autoscale:{c.id}:{t.date()}"
    budget_month(db, lock=True)  # the allowance is read again behind the same lock that guards the monthly budget
    if scaled_this_month(db) + step > p.scale_limit:
        return 0
    camp.commit_budget(db, c, step, key, note="autoscale")
    db.commit()
    entry = db.scalars(select(BudgetEntry).where(BudgetEntry.idempotency_key == key)).one()
    try:
        api.set_ad_set_budget(best.provider_ref, float(best.budget + step))
    except DomainError as e:
        if not (isinstance(e, ProviderError) and _uncertain(e)):
            entry.note = "autoscale refused"
            db.execute(insert(BudgetEntry).values(org_id=org_of(db), month=entry.month, kind="release", amount=step, campaign_id=c.id, idempotency_key=f"release:{entry.id}").on_conflict_do_nothing())
            activity(db, "error", f"Could not raise the budget of {c.name}", body=e.message, campaign_id=c.id, actor="autopilot")
            db.commit()
            return 0
    best.budget += step
    c.budget_total += step
    c.daily_budget = (c.budget_total / days).quantize(Decimal("0.01"))
    _within_total(db, c)
    _record(db, c, "raise_budget", f"Added {inr(step)} to {c.name}", f"A lead costs {inr(spend / leads)}, within your limit of {inr(p.target_cpl)}. The extra went to {best.name}.",
            [("Leads so far", str(leads)), ("Cost of a lead", inr(spend / leads)), ("Added this month", f"{inr(scaled_this_month(db))} of {inr(p.scale_limit)} allowed")], step)
    db.commit()
    return 1


def tune_all(db: Session) -> int:
    got = permission(db)
    if got is None:
        return 0
    n = 0
    for c in list(db.scalars(select(Campaign).where(Campaign.channel == "meta_ads", Campaign.status == "active").order_by(Campaign.created_at))):
        try:
            n += tune(db, c, got[0])
        except DomainError as e:
            db.rollback()
            log.warning("tuning %s stopped: %s", c.id, e.code)
            activity(db, "error", f"Could not adjust {c.name}", body=e.message, campaign_id=c.id, actor="autopilot")
            db.commit()
    return n


# ---------------------------------------------------------------- new work


def _alone(db: Session) -> bool:
    """Only one worker plans for an organisation at a time."""
    return bool(db.scalar(text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"), {"k": f"autopilot:{org_of(db)}"}))


def _pending(db: Session, channel: str) -> bool:
    return db.scalar(select(Campaign.id).where(Campaign.channel == channel, Campaign.status.in_(("draft", "pending_approval", "launching")), Campaign.created_at > now(db) - timedelta(days=14)).limit(1)) is not None


def fill_calendar(db: Session) -> Approval | None:
    """Plan the next week when the calendar is running low. Returns an approval that is ready to carry out, if
    the owner allowed publishing without asking."""
    got = permission(db)
    if got is None or got[0].posts_per_week == 0 or not _alone(db):
        return None
    p, standing = got
    if social.upcoming(db, 7) > p.posts_per_week // 2 or _pending(db, "social"):
        return None
    social.require_connection(db, set(p.platforms))
    plans = db.scalar(select(func.count()).select_from(Campaign).where(Campaign.channel == "social")) or 0
    c = social.plan_with_ai(db, theme=THEMES[plans % len(THEMES)], count=p.posts_per_week, per_week=p.posts_per_week, reels=1 if p.reels and plans % 2 == 0 else 0, platforms=list(p.platforms))
    a = camp.request_approval(db, c, by="autopilot")
    if p.publish == "ask":
        return None
    if camp.unfinished(db, a.payload):
        a.result = {"standing": True}  # `go_on` approves it when the pictures are finished
        return None
    camp.approve_by_policy(db, a, f"Allowed by your standing permission of {standing.decided_at:%d %B %Y}")
    return a


def go_on(db: Session, campaign_ids: list[uuid.UUID]) -> list[Approval]:
    """Approve plans that only waited for their pictures, if the owner's permission is still in force."""
    got = permission(db)
    if got is None or got[0].publish != "auto":
        return []
    out = []
    for a in db.scalars(select(Approval).where(Approval.subject_id.in_(campaign_ids), Approval.status == "pending")):
        if a.result.get("standing") and not camp.unfinished(db, a.payload):
            camp.approve_by_policy(db, a, f"Allowed by your standing permission of {got[1].decided_at:%d %B %Y}")
            out.append(a)
    return out


def draft_campaign(db: Session) -> Approval | None:
    """When advertising money is idle, prepare a campaign and ask. Spending always needs the owner's own yes."""
    got = permission(db)
    if got is None or not got[0].draft_campaigns or not _alone(db):
        return None
    limit = budget_month(db).marketing_limit
    free = limit - camp.committed(db)
    page = social.landing_page(db)
    if free < max(Decimal(3000), limit * Decimal("0.3")) or page is None or not is_connected(db, "meta_ads") or _pending(db, "meta_ads"):
        return None
    if db.scalar(select(Campaign.id).where(Campaign.channel == "meta_ads", or_(Campaign.status.in_(("active", "paused")), Campaign.created_at > now(db) - timedelta(days=7))).limit(1)):
        return None
    try:
        meta_ads.require_account(db)
    except DomainError:
        return None
    areas = [a.name for a in db.scalars(select(MarketArea).where(MarketArea.segment == "residential").order_by(MarketArea.score.desc()).limit(3))]
    llm = get_llm(org_mode(db))
    angle = "New enquiries from people in our best areas"
    body, usage = meta_ads.write_ads(db, llm, {**business_context(db), "angle": angle, "areas": areas})
    charge(db, "ai", "meta_ads", usage.cost, simulated=llm.simulated)
    budget = Decimal(int(min(free, limit * Decimal("0.4")) // 100) * 100)
    c = camp.create_campaign(db, name=f"Facebook and Instagram enquiries, {now(db):%d %b}", channel="meta_ads", segment="b2c", content=meta_ads.afford(body, budget, 14), budget_total=budget, days=14,
                             audience={"areas": areas}, rationale=angle, landing_page_id=page)
    activity(db, "campaign", f"Prepared a campaign for your approval: {c.name}", body=f"{inr(free)} of this month's budget is not in use.", campaign_id=c.id, actor="autopilot")
    return camp.request_approval(db, c, by="autopilot")
