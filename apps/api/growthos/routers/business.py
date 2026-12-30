"""Onboarding, business knowledge, settings, integrations, usage and data controls."""
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from growthos.adapters.registry import PROVIDERS, credentials
from growthos.config import get_settings
from growthos.core.db import now, org_of, system_session, utcnow
from growthos.core.errors import DomainError, Invalid, NotFound
from growthos.core.money import inr
from growthos.core.ratelimit import hit
from growthos.core.security import encrypt_json
from growthos.industries.base import get_industry
from growthos.models import AuditLog, Integration, Knowledge, Organization, Suppression, UsageRecord
from growthos.routers.deps import ORG_COOKIE, Db, Me, Principal, dump, need
from growthos.services import campaigns, knowledge, meta_connect, profile, simulator
from growthos.services.appointments import DEFAULT_HOURS
from growthos.services.common import api_spend, audit, budget_month, get_or_404, get_org
from growthos.services.leads import suppress
from growthos.services.scoring import DEFAULT_WEIGHTS, LABELS, weights
from growthos.worker.jobs import enqueue

router = APIRouter(tags=["Business"])
Admin = Annotated[Principal, Depends(need("settings"))]


class ProfileIn(BaseModel):
    website: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=3000)
    products: list[str] = Field(default_factory=list, max_length=20)
    customer_types: list[str] = Field(default_factory=list, max_length=20)
    locations: list[str] = Field(default_factory=list, max_length=30)
    pricing_notes: str = Field(default="", max_length=2000)
    avg_deal_b2b: Decimal = Field(default=Decimal(0), ge=0, le=10**9)
    avg_deal_b2c: Decimal = Field(default=Decimal(0), ge=0, le=10**9)
    brand_voice: str = Field(default="", max_length=500)
    objectives: str = Field(default="", max_length=1000)
    channels: list[str] = Field(default_factory=list, max_length=10)
    monthly_budget: Decimal = Field(default=Decimal(0), ge=0, le=10**9)


FIELDS = ("website", "description", "products", "customer_types", "locations", "pricing_notes", "avg_deal_b2b", "avg_deal_b2c", "brand_voice", "objectives", "channels")


@router.get("/profile")
def read_profile(db: Db, _: Me) -> dict[str, Any]:
    p, org = profile.get_profile(db), get_org(db)
    return dump(p, *FIELDS, "intelligence", "confirmed_at", monthly_budget=org.settings.get("monthly_budget", 0), industry=org.industry, name=org.name)


@router.put("/profile")
def save_profile(body: ProfileIn, db: Db, p: Admin) -> dict[str, bool]:
    row, org = profile.get_profile(db), get_org(db)
    for f in FIELDS:
        setattr(row, f, getattr(body, f))
    _set_budget(db, org, body.monthly_budget)
    audit(db, p.name, "profile.updated", row)
    return {"ok": True}


def _set_budget(db: Any, org: Organization, amount: Decimal) -> None:
    used = campaigns.committed(db)
    if amount < used:
        raise Invalid(f"{inr(used)} is already committed to campaigns this month. End a campaign before setting a lower budget.")
    org.settings = {**org.settings, "monthly_budget": float(amount)}
    db.flush()
    budget_month(db, lock=True).marketing_limit = amount


@router.post("/profile/analyse")
def analyse(db: Db, p: Admin) -> dict[str, Any]:
    hit(f"analyse:{p.org_id}", 10, 3600)
    return profile.analyse(db)


class ConfirmIn(BaseModel):
    intelligence: dict[str, Any]
    confirmed_facts: list[str] = Field(max_length=30)


@router.post("/profile/confirm")
def confirm(body: ConfirmIn, db: Db, p: Admin) -> dict[str, bool]:
    try:
        profile.confirm(db, body.intelligence, body.confirmed_facts)
    except ValueError as e:
        raise Invalid("Some of the profile text is too long or missing") from e
    audit(db, p.name, "profile.confirmed", None, facts=len(body.confirmed_facts))
    return {"ok": True}


# ---------------------------------------------------------------- knowledge


class KnowledgeIn(BaseModel):
    kind: Literal["fact", "faq", "document"] = "faq"
    title: str = Field(min_length=2, max_length=300)
    content: str = Field(min_length=2, max_length=10000)
    status: Literal["draft", "approved", "archived"] = "approved"


@router.get("/knowledge")
def list_knowledge(db: Db, _: Me) -> list[dict[str, Any]]:
    return [dump(k, "id", "kind", "title", "content", "source", "status", "created_at") for k in
            db.scalars(select(Knowledge).where(Knowledge.status != "archived").order_by(Knowledge.status.desc(), Knowledge.kind, Knowledge.title))]


@router.post("/knowledge")
def add_knowledge(body: KnowledgeIn, db: Db, p: Admin) -> dict[str, Any]:
    k = knowledge.save(db, **body.model_dump())
    audit(db, p.name, "knowledge.saved", k, status=k.status)
    return {"id": k.id}


@router.put("/knowledge/{kid}")
def edit_knowledge(kid: uuid.UUID, body: KnowledgeIn, db: Db, p: Admin) -> dict[str, bool]:
    k = get_or_404(db, Knowledge, kid, "Knowledge item")
    k.embedding, k.embedder = knowledge.embed(db, f"{body.title}\n{body.content}", "document")
    k.title, k.content, k.status, k.kind = body.title, body.content, body.status, k.kind if k.kind == "memory" else body.kind
    audit(db, p.name, "knowledge.saved", k, status=k.status)
    return {"ok": True}


@router.delete("/knowledge/{kid}")
def delete_knowledge(kid: uuid.UUID, db: Db, p: Admin) -> dict[str, bool]:
    db.delete(get_or_404(db, Knowledge, kid, "Knowledge item"))
    audit(db, p.name, "knowledge.deleted", None, id=str(kid))
    return {"ok": True}


# ---------------------------------------------------------------- settings


class SettingsIn(BaseModel):
    monthly_budget: Decimal | None = Field(default=None, ge=0, le=10**9)
    monthly_api_limit: Decimal | None = Field(default=None, ge=0, le=10**7)
    run_cost_limit: Decimal | None = Field(default=None, ge=1, le=10**6)
    email_daily_cap: int | None = Field(default=None, ge=1, le=500)
    auto_follow_up: bool | None = None
    auto_pause: bool | None = None
    auto_pause_min_spend: Decimal | None = Field(default=None, ge=500, le=10**7)
    qualify_at: int | None = Field(default=None, ge=30, le=95)
    retention_days: int | None = Field(default=None, ge=30, le=3650)
    postal_address: str | None = Field(default=None, max_length=300)
    hours: dict[str, Any] | None = None
    scoring: dict[Literal["b2b", "b2c"], dict[str, int]] | None = None
    assumptions: dict[str, float] | None = None


@router.get("/settings")
def read_settings(db: Db, _: Me) -> dict[str, Any]:
    org, month = get_org(db), budget_month(db)
    s, rule = org.settings, (org.settings.get("auto_rules") or {}).get("pause_no_results", {})
    ind = get_industry(org.industry)
    est = ind.estimator
    return {
        "org": dump(org, "id", "name", "slug", "mode", "industry", "timezone", "currency", "automation_paused", "widget_key", "demo_clock_days"),
        "now": now(db), "industry_label": ind.label, "monthly_budget": month.marketing_limit, "monthly_api_limit": month.api_limit, "budget_committed": campaigns.committed(db), "budget_spent": campaigns.spent(db),
        "api_spent": api_spend(db), "run_cost_limit": s.get("run_cost_limit", 300), "email_daily_cap": s.get("email_daily_cap", 40), "auto_follow_up": s.get("auto_follow_up", True),
        "auto_pause": rule.get("enabled", False), "auto_pause_min_spend": rule.get("min_spend", 3000), "qualify_at": s.get("qualify_at", 65), "retention_days": s.get("retention_days", 730),
        "postal_address": s.get("postal_address", ""), "hours": {**DEFAULT_HOURS, **(s.get("hours") or {})}, "scoring": {k: weights(db, k) for k in DEFAULT_WEIGHTS}, "scoring_labels": LABELS,
        "assumptions": {**est.assumptions, **(s.get("assumptions") or {})} if est else None, "embed_url": f"{get_settings().public_web_url}/embed.js", "web_url": get_settings().public_web_url}


@router.patch("/settings")
def update_settings(body: SettingsIn, db: Db, p: Admin) -> dict[str, bool]:
    org = get_org(db)
    data = body.model_dump(exclude_none=True)
    if (amount := data.pop("monthly_budget", None)) is not None:
        _set_budget(db, org, amount)
    if (limit := data.pop("monthly_api_limit", None)) is not None:
        budget_month(db, lock=True).api_limit = limit
        org.settings = {**org.settings, "monthly_api_limit": float(limit)}
    if "hours" in data:
        h = {**DEFAULT_HOURS, **{k: v for k, v in data["hours"].items() if k in DEFAULT_HOURS}}
        if not h["days"] or not all(isinstance(d, int) and 0 <= d <= 6 for d in h["days"]) or str(h["start"]) >= str(h["end"]):
            raise Invalid("Choose at least one working day and an end time after the start time")
        data["hours"] = h
    if "scoring" in data:
        for kind, w in data["scoring"].items():
            if set(w) != set(DEFAULT_WEIGHTS[kind]) or any(not 0 <= v <= 100 for v in w.values()) or sum(w.values()) == 0:
                raise Invalid("Scoring weights must be between 0 and 100, with at least one above 0")
    if "assumptions" in data:
        est = get_industry(org.industry).estimator
        if est is None or set(data["assumptions"]) - set(est.assumptions) or any(v < 0 for v in data["assumptions"].values()):
            raise Invalid("Unknown or negative assumption")
        for k in ("yield_kwh_per_kw_year", "tariff_residential", "tariff_commercial", "roof_m2_per_kw"):
            if data["assumptions"].get(k) == 0:
                raise Invalid("Yield, tariffs and roof area per kW must be above zero")
    rule = {k: data.pop(k) for k in ("auto_pause", "auto_pause_min_spend") if k in data}
    if rule:
        old = (org.settings.get("auto_rules") or {}).get("pause_no_results", {})
        data["auto_rules"] = {"pause_no_results": {"enabled": rule.get("auto_pause", old.get("enabled", False)), "min_spend": float(rule.get("auto_pause_min_spend", old.get("min_spend", 3000)))}}
    org.settings = {**org.settings, **{k: float(v) if isinstance(v, Decimal) else v for k, v in data.items()}}
    audit(db, p.name, "settings.updated", None, changed=sorted(body.model_dump(exclude_none=True)))
    return {"ok": True}


class PauseIn(BaseModel):
    paused: bool


@router.post("/automation")
def set_automation(body: PauseIn, db: Db, p: Annotated[Principal, Depends(need("campaigns"))]) -> dict[str, bool]:
    """Global stop for everything autonomous. Marketers can pause; the same role can resume."""
    get_org(db).automation_paused = body.paused
    audit(db, p.name, "automation.paused" if body.paused else "automation.resumed")
    return {"paused": body.paused}


# ---------------------------------------------------------------- integrations


@router.get("/integrations")
def list_integrations(db: Db, _: Me) -> list[dict[str, Any]]:
    org = get_org(db)
    rows = {i.provider: i for i in db.scalars(select(Integration))}
    since = utcnow() - timedelta(days=30)
    usage = {k: (n, c) for k, n, c in db.execute(select(UsageRecord.provider, func.sum(UsageRecord.units), func.sum(UsageRecord.cost)).where(
        UsageRecord.created_at >= since, UsageRecord.simulated == (org.mode == "demo")).group_by(UsageRecord.provider))}
    out = []
    for p in PROVIDERS.values():
        if p.shares or (p.module and p.module != org.industry):
            continue
        i = rows.get(p.key)
        status = "simulated" if org.mode == "demo" else "ready" if not p.needs_credentials else i.status if i and i.credentials else "not_connected"
        n, c = usage.get(p.key, (0, 0))
        out.append({"key": p.key, "name": p.name, "category": p.category, "purpose": p.purpose, "permissions": p.permissions, "docs": p.docs, "status": status,
                    "has_credentials": bool(i and i.credentials), "needs_credentials": p.needs_credentials, "config": {k: v for k, v in i.config.items() if k != "meta_user_id"} if i else {}, "last_tested_at": i.last_tested_at if i else None,
                    "last_error": i.last_error if i else "", "usage": n, "cost": c, "unit_cost": p.unit_cost,
                    "fields": [{"key": f.key, "label": f.label, "secret": f.secret, "required": f.required, "help": f.help} for f in p.fields]})
    s = get_settings()
    ai = "simulated" if org.mode == "demo" else "ready" if s.anthropic_api_key else "server_setting"
    n, c = usage.get("ai", (0, 0))
    out.insert(0, {"key": "anthropic", "name": "Claude", "category": "AI", "purpose": "Plans, writes and answers customers", "permissions": ["Set by the server administrator"], "docs": "https://platform.claude.com/docs",
                   "status": ai, "has_credentials": False, "needs_credentials": False, "config": {"model": s.anthropic_model}, "last_tested_at": None, "last_error": "", "usage": n, "cost": c, "unit_cost": 0, "fields": []})
    return out


@router.put("/integrations/{provider}")
def save_integration(provider: str, body: dict[str, str], db: Db, p: Admin) -> dict[str, bool]:
    spec = PROVIDERS.get(provider)
    if spec is None or not spec.needs_credentials or spec.shares:
        raise NotFound("Integration not found")
    old = credentials(db, provider) or {}
    # Blank secrets mean "keep the saved one"; secrets are never sent back to the browser.
    data = {f.key: (body.get(f.key) or "").strip() or (old.get(f.key, "") if f.secret else "") for f in spec.fields}
    missing = [f.label for f in spec.fields if f.required and not data[f.key]]
    if missing:
        raise Invalid("Fill in: " + ", ".join(missing))
    row = db.scalar(select(Integration).where(Integration.provider == provider)) or Integration(org_id=org_of(db), provider=provider)
    row.credentials = encrypt_json({k: v for k, v in data.items() if v})
    row.config = {f.key: data[f.key] for f in spec.fields if not f.secret and data[f.key]}
    row.status, row.last_error, row.last_tested_at = "untested", "", None
    db.add(row)
    audit(db, p.name, "integration.saved", None, provider=provider)
    return {"ok": True}


@router.post("/integrations/{provider}/test")
def test_integration(provider: str, db: Db, p: Admin) -> dict[str, Any]:
    """Make a real, read-only call with the saved credentials, even in a demo organisation."""
    spec = PROVIDERS.get(provider)
    row = db.scalar(select(Integration).where(Integration.provider == provider))
    if spec is None or spec.test is None or row is None or not row.credentials:
        raise Invalid("Save credentials before testing")
    hit(f"itest:{p.org_id}", 20, 600)
    try:
        message = spec.test(spec.real(credentials(db, provider) or {}))
        row.status, row.last_error = "connected", ""
    except DomainError as e:
        row.status, row.last_error, message = "error", e.message, e.message
    row.last_tested_at = utcnow()
    return {"ok": row.status == "connected", "message": message}


@router.delete("/integrations/{provider}")
def disconnect(provider: str, db: Db, p: Admin) -> dict[str, bool]:
    row = db.scalar(select(Integration).where(Integration.provider == provider))
    if row:
        meta_connect.release(db, row)
        db.delete(row)
        audit(db, p.name, "integration.removed", None, provider=provider)
    return {"ok": True}


# ---------------------------------------------------------------- governance


@router.get("/audit")
def audit_log(db: Db, _: Admin, before: uuid.UUID | None = None, limit: int = 50) -> list[dict[str, Any]]:
    q = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 200))
    return [dump(a, "id", "actor", "action", "subject_type", "subject_id", "detail", "created_at") for a in db.scalars(q)]


@router.get("/suppressions")
def suppressions(db: Db, _: Me) -> list[dict[str, Any]]:
    return [dump(s, "id", "channel", "value", "reason", "created_at") for s in db.scalars(select(Suppression).order_by(Suppression.created_at.desc()).limit(500))]


class SuppressIn(BaseModel):
    channel: Literal["email", "whatsapp", "phone"]
    value: str = Field(max_length=200)


@router.post("/suppressions")
def add_suppression(body: SuppressIn, db: Db, p: Annotated[Principal, Depends(need("leads"))]) -> dict[str, bool]:
    suppress(db, body.channel, body.value, f"added by {p.name}")
    audit(db, p.name, "suppression.added", None, channel=body.channel)
    return {"ok": True}


@router.delete("/orgs/current")
def delete_org(confirm: str, res: Response, p: Annotated[Principal, Depends(need("owner"))]) -> dict[str, bool]:
    """Permanently delete the business and everything in it."""
    with system_session() as db:
        org = db.get(Organization, p.org_id)
        if org is None or confirm != org.name:
            raise Invalid("Type the business name exactly to confirm")
        db.delete(org)
    res.delete_cookie(ORG_COOKIE, path="/")
    return {"ok": True}


# ---------------------------------------------------------------- demo


@router.post("/demo/advance")
def advance(db: Db, p: Annotated[Principal, Depends(need("agent"))]) -> dict[str, Any]:
    hit(f"advance:{p.org_id}", 30, 60)
    done = {**simulator.advance_day(db), "now": now(db)}
    enqueue(db, "email_repeats")
    return done
