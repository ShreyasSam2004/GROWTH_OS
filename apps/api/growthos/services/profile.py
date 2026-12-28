"""Business understanding: website analysis, editable intelligence, and confirmed facts."""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.adapters.registry import get_adapter, org_mode
from growthos.agent.llm import get_llm, untrusted
from growthos.core.db import now, org_of
from growthos.core.errors import DomainError
from growthos.industries.base import get_industry
from growthos.models import BusinessProfile, Knowledge
from growthos.services import knowledge
from growthos.services.common import charge, get_org
from growthos.services.content import Intelligence


def get_profile(db: Session) -> BusinessProfile:
    p = db.scalar(select(BusinessProfile))
    if p is None:
        p = BusinessProfile(org_id=org_of(db))
        db.add(p)
        db.flush()
        db.refresh(p)
    return p


def business_context(db: Session) -> dict[str, Any]:
    """Compact, stable description of the business for prompts."""
    org, p = get_org(db), get_profile(db)
    ind = get_industry(org.industry)
    return {"business": org.name, "industry": ind.label, "description": p.description, "products": p.products, "locations": p.locations,
            "brand_voice": p.brand_voice, "selling_points": p.intelligence.get("selling_points") or list(ind.usps),
            "average_deal_b2b": float(p.avg_deal_b2b or 0), "average_deal_b2c": float(p.avg_deal_b2c or 0),
            "monthly_budget": float(org.settings.get("monthly_budget", 0)), "preferred_channels": p.channels}


def analyse(db: Session) -> dict[str, Any]:
    """Read the owner's website and draft an intelligence profile. Nothing here is approved until confirmed."""
    org, p = get_org(db), get_profile(db)
    ind = get_industry(org.industry)
    site, note = "", ""
    if p.website:
        try:
            reader = get_adapter(db, "website")
            if reader.simulated:
                # Invented website text must never become a fact that is repeated to customers.
                note = "Demo workspaces do not read your real website. This profile uses only what you told us."
            else:
                page = reader.fetch(p.website)
                site = untrusted(page.url, page.text)
        except DomainError as e:
            note = f"Your website could not be read: {e.message}. This profile uses only what you told us."
    llm = get_llm(org_mode(db))
    result, usage = llm.structured("intelligence", (
        "Build a business intelligence profile for this company. Mark each fact with its basis: 'website' only if the website text states it, "
        "'owner' if the owner's answers state it, otherwise 'inferred'. Do not invent awards, client names, prices or numbers. "
        "For competitor positioning, describe how to stand out against typical local alternatives without naming companies you have no evidence about."),
        {**business_context(db), "objective": p.objectives, "customer_types": p.customer_types, "website_text": site,
         "segments": [{"name": s.label, "kind": s.kind, "pains": s.pains} for s in ind.segments], "keywords": ind.keywords}, Intelligence)
    charge(db, "ai", "intelligence", usage.cost, simulated=llm.simulated)
    p.intelligence = {**result.model_dump(), "note": note, "generated_by": llm.name}
    p.confirmed_at = None
    db.flush()
    return dict(p.intelligence)


def confirm(db: Session, intelligence: dict[str, Any], confirmed_facts: list[str]) -> None:
    """Persist only what the owner ticked. Everything else stays out of customer conversations."""
    org, p = get_org(db), get_profile(db)
    ind = get_industry(org.industry)
    clean = Intelligence.model_validate({k: v for k, v in intelligence.items() if k in Intelligence.model_fields})
    p.intelligence = {**dict(p.intelligence), **clean.model_dump()}
    p.confirmed_at = now(db)
    for old in db.scalars(select(Knowledge).where(Knowledge.kind == "fact", Knowledge.source == "onboarding")):
        old.status = "archived"
    for fact in dict.fromkeys(f.strip() for f in confirmed_facts if f.strip()):
        knowledge.save(db, kind="fact", title=fact[:300], content=fact, source="onboarding")
    if p.products:
        knowledge.save(db, kind="fact", title="Products and services", content="We offer: " + ", ".join(map(str, p.products)) + ".", source="onboarding")
    if p.locations:
        knowledge.save(db, kind="fact", title="Service areas and locations", content="We serve: " + ", ".join(map(str, p.locations)) + ".", source="onboarding")
    if p.pricing_notes:
        knowledge.save(db, kind="fact", title="Pricing and cost", content=p.pricing_notes, source="onboarding")
    # Industry FAQs are only suggestions: saved as drafts for the owner to approve.
    for q, a in ind.faqs:
        if not db.scalar(select(Knowledge.id).where(Knowledge.title == q)):
            knowledge.save(db, kind="faq", title=q, content=a, source="industry template", status="draft")
    if org.onboarded_at is None:
        org.onboarded_at = now(db)
    db.flush()
