"""Evidence-based recommendations from measured results. Each rule states its evidence, says when data is
thin, and never claims cause and effect."""
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growthos.adapters.registry import get_adapter
from growthos.core.db import now, org_of
from growthos.core.errors import Conflict, Invalid
from growthos.core.money import inr
from growthos.models import Approval, Campaign, Conversation, Experiment, Lead, MetricDaily, Recommendation
from growthos.services import campaigns as camp
from growthos.services.analytics import MIN_RESULTS, compare_rates, report
from growthos.services.common import activity, audit, budget_month, get_or_404, get_org


def money(v: float | Decimal | None) -> str:
    return inr(float(v or 0))


def _add(db: Session, out: list[Recommendation], *, key: str, run_id: uuid.UUID | None, **kw: Any) -> None:
    """One open recommendation per subject; a dismissed one stays dismissed for the month."""
    key = f"{key}:{now(db):%Y-%m}"
    row = db.scalar(select(Recommendation).where(Recommendation.dedupe_key == key))
    if row is None:
        row = Recommendation(org_id=org_of(db), dedupe_key=key, run_id=run_id, created_at=now(db), **kw)
        db.add(row)
    elif row.status == "open":
        for k, v in kw.items():
            setattr(row, k, v)
    else:
        return
    out.append(row)


def generate(db: Session, run_id: uuid.UUID | None = None) -> list[Recommendation]:
    r = report(db, 30)
    out: list[Recommendation] = []
    ads = [c for c in r["campaigns"] if c["channel"] in camp.ADS and c["spend"] > 0]
    live = [c for c in ads if c["status"] == "active"]
    ok = [c for c in live if c["qualified"] >= MIN_RESULTS and c["cost_per_qualified"]]
    typical = sum(c["spend"] for c in ads) / max(1, sum(c["qualified"] for c in ads))

    for c in live:
        if c["qualified"] == 0 and c["clicks"] >= 100 and c["spend"] >= 2 * typical:
            _add(db, out, key=f"pause:{c['id']}", run_id=run_id, kind="budget", title=f"Pause {c['name']}",
                 rationale=f"It has spent {money(c['spend'])} on {c['clicks']} clicks without a qualified lead, while your ads overall average {money(typical)} per qualified lead.",
                 evidence=[{"label": "Spend", "value": money(c["spend"])}, {"label": "Clicks", "value": str(c["clicks"])}, {"label": "Qualified leads", "value": "0"}],
                 action={"type": "pause_campaign", "campaign_id": c["id"], "label": "Pause campaign"})
    if len(ok) >= 2:
        best, worst = min(ok, key=lambda c: c["cost_per_qualified"]), max(ok, key=lambda c: c["cost_per_qualified"])
        p = compare_rates(best["qualified"], best["clicks"], worst["qualified"], worst["clicks"])
        if worst["cost_per_qualified"] > 1.4 * best["cost_per_qualified"]:
            solid = p < .1
            free = budget_month(db).marketing_limit - camp.committed(db)
            step = min(Decimal(str(round(best["spend"] * .2, -2))), max(free, Decimal(0)))
            can = best["channel"] == "google_ads" and step >= 500
            _add(db, out, key=f"shift:{best['id']}", run_id=run_id, kind="budget", data_quality="sufficient" if solid else "limited",
                 title=f"Put more budget behind {best['name']}" if can else f"Favour {best['name']} when you next plan budget",
                 rationale=(f"Each qualified lead has cost {money(best['cost_per_qualified'])} here, against {money(worst['cost_per_qualified'])} from {worst['name']}. "
                            + ("The gap is larger than chance would usually explain." if solid else "The numbers are still small, so treat this as a lead to test and not a conclusion.")),
                 evidence=[{"label": best["name"], "value": f"{best['qualified']} qualified from {best['clicks']} clicks"},
                           {"label": worst["name"], "value": f"{worst['qualified']} qualified from {worst['clicks']} clicks"}],
                 action={"type": "increase_budget", "campaign_id": best["id"], "amount": float(step), "label": f"Add {money(step)}"} if can else {})
    areas = [a for a in r["areas"] if a["name"] != "Not recorded" and a["qualified"] >= 3]
    if areas:
        top = areas[0]
        _add(db, out, key=f"area:{top['name']}", run_id=run_id, kind="market", data_quality="sufficient" if top["qualified"] >= 8 else "limited",
             title=f"Test a campaign focused on {top['name']}",
             rationale=f"{top['name']} produced {top['qualified']} qualified leads in 30 days, more than any other area. A focused test would show whether demand there is stronger or whether your ads simply ran there more.",
             evidence=[{"label": a["name"], "value": f"{a['qualified']} qualified of {a['leads']}"} for a in areas[:4]],
             action={"type": "ask_agent", "label": "Ask the agent to draft it", "objective": f"Draft a hyperlocal campaign for individual customers in {top['name']} and an experiment comparing it with our current ads."})
    waiting = db.scalar(select(func.count()).select_from(Conversation).where(Conversation.unread > 0, Conversation.status != "closed")) or 0
    if waiting:
        _add(db, out, key="reply", run_id=run_id, kind="sales", title=f"Reply to {waiting} waiting conversation{'s' if waiting > 1 else ''}",
             rationale="These customers wrote to you and need a person. They are your warmest opportunities right now.", evidence=[{"label": "Waiting", "value": str(waiting)}],
             action={"type": "open", "href": "/conversations", "label": "Open conversations"})
    hot = db.scalar(select(func.count()).select_from(Lead).where(Lead.intent == "stated", Lead.stage.in_(("qualified", "contacted", "interested")))) or 0
    if hot >= 3:
        _add(db, out, key="hot", run_id=run_id, kind="sales", title=f"Offer appointments to {hot} interested customers",
             rationale="They told you they are interested but have not booked. Moving them forward costs nothing in advertising.", evidence=[{"label": "Interested, not booked", "value": str(hot)}],
             action={"type": "open", "href": "/crm?intent=stated", "label": "See these customers"})
    proposals = db.scalar(select(func.coalesce(func.sum(Lead.deal_value), 0)).where(Lead.stage == "proposal")) or Decimal(0)
    if proposals:
        _add(db, out, key="proposals", run_id=run_id, kind="sales", title=f"Follow up on {money(proposals)} of open proposals",
             rationale="These deals are closest to revenue.", evidence=[{"label": "Open proposal value", "value": money(proposals)}],
             action={"type": "open", "href": "/crm?stage=proposal", "label": "See proposals"})
    if (free := budget_month(db).marketing_limit - camp.committed(db)) > budget_month(db).marketing_limit * Decimal("0.4") and not live:
        _add(db, out, key="unused", run_id=run_id, kind="budget", title=f"{money(free)} of this month's budget is not in use",
             rationale="No advertising is live. The agent can propose where to use it.", evidence=[{"label": "Unused", "value": money(free)}],
             action={"type": "ask_agent", "label": "Ask the agent for a plan", "objective": "Plan and draft campaigns for this month's unused marketing budget."})
    for x in db.scalars(select(Experiment).where(Experiment.status == "running")):
        _experiment(db, out, x, run_id)
    db.flush()
    current = {x.id for x in out}
    for old in db.scalars(select(Recommendation).where(Recommendation.status == "open")):
        if old.id not in current:
            db.delete(old)  # no longer supported by the numbers
    db.flush()
    return out


def results(db: Session, x: Experiment) -> list[dict[str, Any]]:
    from growthos.services.analytics import is_qualified

    rows = []
    for c in db.scalars(select(Campaign).where(Campaign.experiment_id == x.id).order_by(Campaign.variant)):
        clicks = db.scalar(select(func.coalesce(func.sum(MetricDaily.clicks), 0)).where(MetricDaily.campaign_id == c.id)) or 0
        hits = sum(is_qualified(v) for v in db.scalars(select(Lead).where(Lead.campaign_id == c.id)))
        rows.append({"variant": c.variant, "campaign_id": str(c.id), "name": c.name, "clicks": clicks, "qualified": hits,
                     "rate": round(hits / clicks, 4) if clicks else None, "status": c.status})
    return rows


def verdict(x: Experiment, rows: list[dict[str, Any]]) -> dict[str, Any]:
    if len(rows) < 2 or any(r["clicks"] < x.min_sample for r in rows):
        need = max((x.min_sample - r["clicks"] for r in rows), default=x.min_sample)
        return {"ready": False, "text": f"Keep running. The smallest variant needs about {max(need, 0)} more clicks before a comparison means anything."}
    a, b = sorted(rows, key=lambda r: -(r["rate"] or 0))[:2]
    p = compare_rates(a["qualified"], a["clicks"], b["qualified"], b["clicks"])
    if p < .05:
        return {"ready": True, "winner": a["variant"], "text": f"{a['name']} converted better ({a['rate']:.1%} against {b['rate']:.1%}). A gap this size is unlikely to be chance."}
    return {"ready": True, "text": "No clear difference between the variants. Choose on cost or preference, or test a bolder change."}


def _experiment(db: Session, out: list[Recommendation], x: Experiment, run_id: uuid.UUID | None) -> None:
    rows = results(db, x)
    v = verdict(x, rows)
    if v["ready"]:
        _add(db, out, key=f"exp:{x.id}", run_id=run_id, kind="experiment", title=f"Result: {x.name}", rationale=v["text"],
             evidence=[{"label": r["name"], "value": f"{r['qualified']} of {r['clicks']} clicks"} for r in rows], action={"type": "open", "href": "/analytics", "label": "See the comparison"})


def apply(db: Session, rec: Recommendation, *, actor: str, user_id: uuid.UUID) -> dict[str, Any]:
    """The owner accepted a recommendation. Accepting is the approval, and it is recorded as one."""
    if rec.status != "open":
        raise Conflict("This recommendation was already handled")
    kind = rec.action.get("type")
    result: dict[str, Any] = {}
    if kind == "pause_campaign":
        camp.set_status(db, get_or_404(db, Campaign, rec.action["campaign_id"], "Campaign"), "paused", actor=actor)
        result = {"message": "Campaign paused"}
    elif kind == "increase_budget":
        c = get_or_404(db, Campaign, rec.action["campaign_id"], "Campaign")
        amount = Decimal(str(rec.action["amount"]))
        if c.status != "active" or not c.provider_ref:
            raise Conflict("That campaign is no longer active")
        camp.commit_budget(db, c, amount, f"increase:{rec.id}")
        days = max(1, int(c.audience["days"]) - (now(db) - (c.started_at or now(db))).days)
        new_daily = c.daily_budget + (amount / days).quantize(Decimal("0.01"))
        db.add(Approval(org_id=org_of(db), kind="change_budget", title=rec.title, subject_type="campaign", subject_id=c.id, payload=dict(rec.action),
                        payload_hash=str(rec.id), amount=amount, status="executed", requested_by="optimiser", decided_by=user_id, decided_at=now(db)))
        get_adapter(db, c.channel).set_daily_budget(c.provider_ref, float(new_daily))
        c.budget_total, c.daily_budget = c.budget_total + amount, new_daily
        activity(db, "campaign", f"Budget increased by {money(amount)}", campaign_id=c.id, actor=actor)
        result = {"message": f"Budget increased by {money(amount)}"}
    elif kind not in ("open", "ask_agent", None):
        raise Invalid("This recommendation cannot be applied automatically")
    rec.status = "accepted"
    audit(db, actor, "recommendation.accepted", rec, title=rec.title, change=dict(rec.action))
    db.flush()
    return result


def auto_rules(db: Session) -> int:
    """Automatic changes the owner authorised in Settings. They can only reduce spending."""
    rule = (get_org(db).settings.get("auto_rules") or {}).get("pause_no_results") or {}
    if not rule.get("enabled") or get_org(db).automation_paused:
        return 0
    n = 0
    for c in report(db, 30)["campaigns"]:
        if c["channel"] in camp.ADS and c["status"] == "active" and c["qualified"] == 0 and c["spend"] >= float(rule.get("min_spend", 3000)):
            camp.set_status(db, db.get_one(Campaign, uuid.UUID(c["id"])), "paused", actor="automatic rule")
            n += 1
    return n
