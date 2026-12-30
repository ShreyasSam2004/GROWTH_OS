"""Core agent tools. Industry modules add their own through Industry.tools."""
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import select

from growthos.adapters.geo import neighbourhoods
from growthos.adapters.real import domain_of
from growthos.adapters.registry import get_adapter, is_connected
from growthos.agent.llm import untrusted
from growthos.agent.registry import Args, ToolContext, ToolSpec
from growthos.core.db import now, org_of
from growthos.core.errors import DomainError, Invalid
from growthos.core.money import inr
from growthos.industries.base import Industry, Segment
from growthos.models import Approval, Campaign, Contact, Experiment, LandingPage, Lead, MarketArea
from growthos.services import (
    analytics,
    appointments,
    autopilot,
    content,
    followups,
    knowledge,
    meta_ads,
    optimiser,
    requested_post,
    social,
)
from growthos.services import campaigns as camp
from growthos.services.common import (
    activity,
    budget_month,
    get_or_404,
    get_org,
    looks_like_injection,
    norm_email,
)
from growthos.services.leads import add_evidence, has_consent, move_stage, upsert_lead
from growthos.services.profile import business_context
from growthos.services.scoring import STRONG, score_lead

STYLE = ("Write plainly and specifically in the business's brand voice. Use only facts from the data. Do not invent customers, results, discounts, "
         "prices or statistics, and do not promise savings figures.")


def brief(lead: Lead) -> dict[str, Any]:
    return {"id": str(lead.id), "name": lead.name, "type": lead.type, "segment": lead.category, "area": lead.locality, "stage": lead.stage, "score": lead.score,
            "confidence": lead.confidence, "email": bool(lead.email), "email_status": lead.email_status, "phone": bool(lead.phone), "website": lead.website,
            "intent": lead.intent}


def _leads(ctx: ToolContext, ids: list[str]) -> list[Lead]:
    try:
        keys = [uuid.UUID(i) for i in ids]
    except ValueError as e:
        raise Invalid("Lead ids must be the exact ids returned by other tools") from e
    rows = list(ctx.db.scalars(select(Lead).where(Lead.id.in_(keys))))
    if not rows:
        raise Invalid("None of those leads exist")
    return rows


# ---------------------------------------------------------------- understanding


class SearchKnowledge(Args):
    """Search approved business facts, FAQs and lessons from earlier runs."""
    query: str = Field(max_length=300)


def search_knowledge(ctx: ToolContext, a: SearchKnowledge) -> dict[str, Any]:
    return {"business": business_context(ctx.db), "facts": knowledge.search(ctx.db, a.query, limit=6),
            "lessons": knowledge.search(ctx.db, a.query, kinds=("memory",), limit=4), "month_budget_free": float(budget_month(ctx.db).marketing_limit - camp.committed(ctx.db))}


class PlanStep(Args):
    title: str = Field(max_length=120)
    status: Literal["todo", "doing", "done", "skipped"] = "todo"


class UpdatePlan(Args):
    """Show the owner your plan in plain words. Call it first, and again whenever a step changes status."""
    steps: list[PlanStep] = Field(min_length=2, max_length=10)


def update_plan(ctx: ToolContext, a: UpdatePlan) -> dict[str, Any]:
    ctx.run.plan = [s.model_dump() for s in a.steps]
    return {"ok": True}


class SaveLesson(Args):
    """Save one durable, evidence-based lesson for future runs, such as which segment replied most."""
    title: str = Field(max_length=120)
    lesson: str = Field(max_length=600)


def save_lesson(ctx: ToolContext, a: SaveLesson) -> dict[str, Any]:
    if looks_like_injection(a.lesson):
        raise Invalid("Lessons must describe results, not instructions")
    knowledge.save(ctx.db, kind="memory", title=a.title, content=a.lesson, source="agent", run_id=ctx.run_id)
    return {"saved": True}


# ---------------------------------------------------------------- market


class ResearchMarket(Args):
    """Get search demand and typical bid prices for keywords in a city."""
    keywords: list[str] = Field(min_length=1, max_length=10)
    city: str = Field(max_length=80)


def research_market(ctx: ToolContext, a: ResearchMarket) -> dict[str, Any]:
    ideas = get_adapter(ctx.db, "google_ads").ideas(a.keywords, a.city)
    ctx.note(f"Checked search demand for {len(ideas)} keywords", f"{sum(i.monthly_searches for i in ideas):,} searches a month in total")
    return {"keywords": [vars(i) for i in ideas[:20]], "total_monthly_searches": sum(i.monthly_searches for i in ideas), "simulated": ctx.simulated}


class AnalyseAreas(Args):
    """Rank neighbourhoods for consumer marketing using your own enquiries and results by area. Says what data is missing."""
    city: str = Field(max_length=80)


def analyse_areas(ctx: ToolContext, a: AnalyseAreas) -> dict[str, Any]:
    results = {r["name"]: r for r in analytics.report(ctx.db, 90)["areas"]}
    rows = []
    for name, lat, lng, kind in neighbourhoods(a.city):
        r = results.get(name)
        area = ctx.db.scalar(select(MarketArea).where(MarketArea.name == name, MarketArea.segment == kind)) or MarketArea(
            org_id=org_of(ctx.db), name=name, segment=kind, source="first-party results", lat=lat, lng=lng)
        area.lat, area.lng = lat, lng
        area.score = min(95, 40 + 6 * r["qualified"] + 2 * r["leads"]) if r else 35
        area.confidence = min(90, 20 + 8 * r["leads"]) if r else 10
        area.signals = [{"label": "Your enquiries in 90 days", "value": str(r["leads"])}, {"label": "Qualified", "value": str(r["qualified"])}] if r else []
        area.missing = [] if r else ["No enquiries from this area yet"]
        area.retrieved_at = now(ctx.db)
        ctx.db.add(area)
        rows.append(area)
    ctx.db.flush()
    rows.sort(key=lambda x: -x.score)
    return {"areas": [{"name": x.name, "segment": x.segment, "score": x.score, "confidence": x.confidence, "missing": x.missing} for x in rows]}


# ---------------------------------------------------------------- businesses


class DiscoverBusinesses(Args):
    """Find businesses of one customer segment in a city. Use a segment key from the industry brief. Only when no key fits, leave segment empty and name the kind of business in plain words."""
    segment: str = ""
    kind: str = Field(default="", max_length=60, description="For example: bakeries. Only when no segment key fits")
    area: str = Field(default="", max_length=80, description="One neighbourhood, to look there only")
    city: str = Field(max_length=80)
    limit: int = Field(default=12, ge=1, le=40)


def discover_businesses(ctx: ToolContext, a: DiscoverBusinesses) -> dict[str, Any]:
    seg = ctx.industry.segment(a.segment)
    if seg is None and not a.segment and a.kind.strip():
        words = " ".join(a.kind.lower().split())
        seg = Segment(words, words[:1].upper() + words[1:], "b2b", words)
    if seg is None or seg.kind != "b2b":
        raise Invalid("Unknown business segment. Options: " + ", ".join(s.key for s in ctx.industry.of_kind("b2b")))
    ctx.pay("google_places", "search", units=-(-a.limit // 20))
    adapter = get_adapter(ctx.db, "google_places")
    found, new = [], 0
    for p in adapter.search(f"{seg.query} {a.area}".strip(), a.city, a.limit):
        ctx.check_time()
        lead, created = upsert_lead(ctx.db, {
            "type": "b2b", "name": p.name, "category": seg.key, "place_ref": p.ref, "phone": p.phone, "website": p.website, "address": p.address, "locality": p.locality,
            "city": p.city or a.city, "lat": p.lat, "lng": p.lng, "source": "discovery", "run_id": ctx.run_id,
            "deal_value": Decimal(str(business_context(ctx.db)["average_deal_b2b"])),
            "provider_content_expires_at": None if adapter.simulated else now(ctx.db) + timedelta(days=30)})
        new += created
        src = "Sample directory (simulated)" if adapter.simulated else "Google Maps"
        rating = f", rated {p.rating} by {p.reviews} people" if p.rating else ""
        add_evidence(ctx.db, lead, "listing", f"Listed as {seg.label.lower()} in {p.locality or a.city}{rating}", src, url=p.source_url, confidence=80, verification="directory listing")
        found.append(lead)
    ctx.db.flush()
    ctx.note(f"Found {len(found)} {seg.label.lower()}", f"{new} new, {len(found) - new} already known", lead_ids=[str(x.id) for x in found[:6]])
    return {"found": len(found), "new": new, "leads": [brief(x) for x in found]}


class LeadIds(Args):
    lead_ids: list[str] = Field(min_length=1, max_length=40)


class ResearchWebsites(LeadIds):
    """Read the official websites of leads and record buying signals with their source."""


SIGNAL_RULES = (("Recently expanded, so running costs are rising", ("new block", "expand", "new branch", "new facility")),
                ("Published a sustainability target", ("carbon", "sustainab", "net zero", "renewable")),
                ("Relies on diesel backup during outages", ("diesel", "generator")),
                ("Operates round the clock", ("round the clock", "24x7", "24/7", "seven days a week")),
                ("Inviting vendors for facility upgrades", ("inviting vendors", "tender", "vendor registration")))


def research_websites(ctx: ToolContext, a: ResearchWebsites) -> dict[str, Any]:
    site = get_adapter(ctx.db, "website")
    out, unreachable, flagged = [], 0, 0
    for lead in _leads(ctx, a.lead_ids):
        ctx.check_time()
        if not lead.website:
            continue
        try:
            page = site.fetch(lead.website)
        except DomainError as e:
            unreachable += 1
            out.append({"id": str(lead.id), "error": e.message})
            continue
        low = page.text.lower()
        signals = [claim for claim, words in SIGNAL_RULES if any(w in low for w in words)]
        for claim in signals:
            add_evidence(ctx.db, lead, "signal", claim, "Company website", url=page.url, confidence=75, verification="read on their website")
        if looks_like_injection(page.text):
            flagged += 1
            add_evidence(ctx.db, lead, "website", "Website contains text that tries to instruct AI tools. It was ignored.", "Security check", url=page.url, confidence=90, verification="automatic check")
        found = {norm_email(w.strip(".,;:()<>")) for w in page.text.split() if "@" in w}
        for address in sorted(x for x in found if x)[:2]:
            _contact(ctx, lead, name="", role="General inbox", email=address, status="unknown", source="Company website", url=page.url, confidence=60)
        entry: dict[str, Any] = {"id": str(lead.id), "signals": signals, "excerpt": untrusted(page.url, page.text[:500])}
        out.append(entry)
    ctx.db.flush()
    n = sum(bool(o.get("signals")) for o in out)
    ctx.note(f"Read {len(out) - unreachable} company websites", f"{n} show signs of need" + (f". {unreachable} could not be opened" if unreachable else "")
             + (f". Ignored suspicious instructions on {flagged}" if flagged else ""))
    return {"results": out}


def _contact(ctx: ToolContext, lead: Lead, *, name: str, role: str, email: str | None, status: str, source: str, url: str | None, confidence: int, phone: str | None = None) -> None:
    email = norm_email(email)
    if ctx.db.scalar(select(Contact.id).where(Contact.lead_id == lead.id, Contact.email == email, Contact.name == name)):
        return
    ctx.db.add(Contact(org_id=org_of(ctx.db), lead_id=lead.id, name=name, role=role, email=email, email_status=status, phone=phone, source=source, source_url=url,
                       confidence=confidence, retrieved_at=now(ctx.db)))


CONTACT_CHECKED = "contacts_looked_up"


class EnrichContacts(LeadIds):
    """Look up professional contacts and decision-makers at businesses, then verify their work email addresses."""


def enrich_contacts(ctx: ToolContext, a: EnrichContacts) -> dict[str, Any]:
    provider = next((p for p in ("apollo", "hunter") if is_connected(ctx.db, p)), "apollo")
    people = get_adapter(ctx.db, provider)
    verifier = get_adapter(ctx.db, "hunter") if is_connected(ctx.db, "hunter") else None
    label = "Sample contact data (simulated)" if people.simulated else provider.title()
    found, verified, none = 0, 0, []
    for lead in _leads(ctx, a.lead_ids):
        ctx.check_time()
        domain = domain_of(lead.website)
        if lead.type != "b2b" or not domain:
            none.append(str(lead.id))
            continue
        seg = ctx.industry.segment(lead.category)
        ctx.pay(provider, "enrich")
        got = people.find(domain, list(seg.roles) if seg and seg.roles else ["Owner", "General Manager"], 2)
        lead.attributes = {**lead.attributes, CONTACT_CHECKED: {"on": now(ctx.db).date().isoformat()}}  # so that nobody pays for the same search again
        if not got:
            none.append(str(lead.id))
        for p in got:
            status = p.email_status
            if p.email and status == "unknown" and verifier:
                ctx.pay("hunter", "verify")
                status = verifier.verify(p.email)
            found += 1
            verified += status == "valid"
            _contact(ctx, lead, name=p.name, role=p.role, email=p.email, status=status, source=label, url=p.source_url, confidence=p.confidence, phone=p.phone)
        ctx.db.flush()
        ctx.db.expire(lead, ["contacts"])
        rank = {"valid": 0, "accept_all": 1, "unknown": 2, "invalid": 3}
        options = [c for c in lead.contacts if c.email]
        if options:
            best = min(options, key=lambda c: (rank.get(c.email_status, 2), -c.confidence))
            lead.email, lead.email_status = best.email, best.email_status
    ctx.db.flush()
    ctx.note(f"Found {found} decision-makers", f"{verified} have a verified email. Nothing on file for {len(none)} businesses")
    return {"contacts_found": found, "verified": verified, "no_contact_found": none}


class ScoreLeads(Args):
    """Score leads against your ideal customer using fixed rules, with an explanation for each. Leave lead_ids empty to score everything found in this run."""
    lead_ids: list[str] = Field(default_factory=list, max_length=80)


def score_leads(ctx: ToolContext, a: ScoreLeads) -> dict[str, Any]:
    leads = _leads(ctx, a.lead_ids) if a.lead_ids else list(ctx.db.scalars(select(Lead).where(Lead.run_id == ctx.run_id)))
    for lead in leads:
        score_lead(ctx.db, lead)
    leads.sort(key=lambda x: -x.score)
    top = leads[:15]
    if top:
        res = ctx.write("lead_explanations", "For each lead, explain in one or two sentences why it is or is not a promising prospect. Refer only to the evidence given. "
                        "Do not say they want to buy unless they said so.", {"leads": [{
                            "lead_id": str(x.id), "name": x.name, "score": x.score, "factors": x.score_detail["factors"], "missing": x.score_detail["missing"], "rule_text": x.score_detail["explanation"],
                            "evidence": [e.claim for e in x.evidence]} for x in top]}, content.LeadExplanations)
        by_id = {i.lead_id: i.explanation for i in res.items}
        for x in top:
            if text := by_id.get(str(x.id)):
                x.score_detail = {**x.score_detail, "explanation": text, "explained_by": ctx.llm.name}
    good = sum(x.score >= STRONG for x in leads)
    ctx.note(f"Scored {len(leads)} prospects", f"{good} are a strong match", lead_ids=[str(x.id) for x in leads[:6]])
    return {"scored": len(leads), "strong": good, "leads": [brief(x) for x in leads[:40]]}


class ListLeads(Args):
    """List existing leads, best first."""
    type: Literal["b2b", "b2c", "any"] = "any"
    stage: str = ""
    min_score: int = Field(default=0, ge=0, le=100)
    limit: int = Field(default=20, ge=1, le=50)


def list_leads(ctx: ToolContext, a: ListLeads) -> dict[str, Any]:
    q = select(Lead).where(Lead.score >= a.min_score).order_by(Lead.score.desc()).limit(a.limit)
    if a.type != "any":
        q = q.where(Lead.type == a.type)
    if a.stage:
        q = q.where(Lead.stage == a.stage)
    return {"leads": [brief(x) for x in ctx.db.scalars(q)]}


# ---------------------------------------------------------------- strategy and campaigns


class CreateStrategy(Args):
    """Write the acquisition strategy and split the budget between channels, using what you found. Do this after research and before drafting campaigns."""
    objective: str = Field(max_length=600)
    budget: float = Field(ge=0, description="Total marketing budget to allocate, in rupees")
    findings: str = Field(max_length=2500, description="The findings the strategy should rest on, with numbers")


def create_strategy(ctx: ToolContext, a: CreateStrategy) -> dict[str, Any]:
    free = float(budget_month(ctx.db).marketing_limit - camp.committed(ctx.db))
    budget = min(a.budget, max(free, 0))
    areas = ctx.db.scalars(select(MarketArea).order_by(MarketArea.score.desc()).limit(8))
    s = ctx.write("strategy", f"Create a customer acquisition strategy. {STYLE} The channel budgets must add up to no more than the budget given. Email and referral need no media budget. "
                  "Prefer few channels done well. Name real risks.", {
                      **business_context(ctx.db), "objective": a.objective, "budget": budget, "findings": a.findings,
                      "segments": [{"key": x.key, "name": x.label, "kind": x.kind} for x in ctx.industry.segments],
                      "areas": [{"name": x.name, "segment": x.segment, "score": x.score} for x in areas], "past_results": analytics.report(ctx.db, 90)["channels"]}, content.Strategy)
    total = sum(c.budget for c in s.channels)
    if total > budget:  # arithmetic is ours, not the model's
        for c in s.channels:
            c.budget = round(c.budget * budget / total, 2)
    ctx.run.strategy = {**s.model_dump(), "budget": budget}
    ctx.note("Proposed a marketing strategy", s.summary)
    return {**s.model_dump(), "budget_available": budget}


class CreatePage(Args):
    """Draft a landing page or a helpful article for search. Ads need a published landing page."""
    title: str = Field(max_length=120)
    kind: Literal["landing", "article"] = "landing"
    language: Literal["en", "ta"] = "en"
    segment: Literal["b2b", "b2c"] = "b2c"
    angle: str = Field(max_length=400, description="Main message and who it is for")


def create_page(ctx: ToolContext, a: CreatePage) -> dict[str, Any]:
    est = ctx.industry.estimator is not None
    plan = ctx.write("page", f"Write a {'landing page' if a.kind == 'landing' else 'useful, non-promotional article'} in {'Tamil' if a.language == 'ta' else 'English'}. {STYLE} "
                     f"{'Set show_estimator to true because the page includes an estimate calculator.' if est and a.kind == 'landing' else 'Set show_estimator to false.'}",
                     {**business_context(ctx.db), "title": a.title, "kind": a.kind, "language": a.language, "angle": a.angle, "estimator": est,
                      "facts": [f["content"] for f in knowledge.search(ctx.db, a.angle, limit=6)], "faqs": [list(f) for f in ctx.industry.faqs], "appointment": ctx.industry.appointment_label}, content.PagePlan)
    page = camp.create_page(ctx.db, title=plan.title, content=plan.content.model_dump(), kind=a.kind, language=a.language, run_id=ctx.run_id)
    ctx.note(f"Drafted {'a landing page' if a.kind == 'landing' else 'an article'}: {page.title}", page_id=str(page.id))
    return {"page_id": str(page.id), "title": page.title, "status": "draft"}


class CreateAdCampaign(Args):
    """Draft a Google search or Meta (Facebook and Instagram) campaign."""
    channel: Literal["google_ads", "meta_ads"]
    name: str = Field(max_length=100)
    budget_total: float = Field(gt=0)
    days: int = Field(default=30, ge=3, le=90)
    landing_page_id: str
    focus_areas: list[str] = Field(default_factory=list, max_length=8)
    angle: str = Field(max_length=400)
    keywords: list[str] = Field(default_factory=list, max_length=20, description="Search keywords chosen from research_market. Google only.")
    experiment_id: str = ""
    variant: str = Field(default="", max_length=2)


def create_ad_campaign(ctx: ToolContext, a: CreateAdCampaign) -> dict[str, Any]:
    page = get_or_404(ctx.db, LandingPage, a.landing_page_id, "Landing page")
    facts = {**business_context(ctx.db), "angle": a.angle, "areas": a.focus_areas, "keywords": a.keywords or list(ctx.industry.keywords)}
    if a.channel == "google_ads":
        body = ctx.write("google_ads", f"Write a responsive search ad. {STYLE} Headlines are at most 30 characters and descriptions at most 90. Keep the given keywords and add negatives for job seekers and unrelated searches.",
                         facts, content.GoogleAdsContent).model_dump()
        if a.keywords:
            body["keywords"] = a.keywords
    else:
        body, usage = meta_ads.write_ads(ctx.db, ctx.llm, facts)
        ctx.account(usage)
        body = meta_ads.afford(body, Decimal(str(a.budget_total)), a.days)
    known = {x.name: x for x in ctx.db.scalars(select(MarketArea).where(MarketArea.name.in_(a.focus_areas)))}
    points = [{"name": n, "lat": x.lat, "lng": x.lng, "radius_km": 4} for n, x in known.items()]
    c = camp.create_campaign(ctx.db, name=a.name, channel=a.channel, segment="b2c", content=body, budget_total=Decimal(str(round(a.budget_total, 2))), days=a.days,
                             audience={"areas": a.focus_areas, "geo": {"points": points}, "age_min": 25}, rationale=a.angle, run_id=ctx.run_id, landing_page_id=page.id,
                             experiment_id=uuid.UUID(a.experiment_id) if a.experiment_id else None, variant=a.variant)
    ctx.note(f"Drafted {camp.CHANNEL_LABEL[a.channel]}: {c.name}", f"{inr(c.budget_total)} over {a.days} days", campaign_id=str(c.id))
    return {"campaign_id": str(c.id), "status": "draft", "daily_budget": float(c.daily_budget)}


class CreateEmailCampaign(Args):
    """Draft personalised outreach to businesses that have a usable work email. Each email uses that business's own evidence."""
    name: str = Field(max_length=100)
    lead_ids: list[str] = Field(default_factory=list, max_length=40, description="Leave empty to use the best leads from this run")
    min_score: int = Field(default=55, ge=0, le=100)
    angle: str = Field(max_length=400)


def write_emails(ctx: ToolContext, leads: list[Lead], angle: str, *, follow_ups: int = 2, note: str = "", **more: Any) -> content.EmailBatch:
    return ctx.write("emails", f"Write one short, personal email per lead: under 110 words, plain text, one clear question at the end. {STYLE} Open with something specific from that lead's evidence and record it in evidence_used. "
                      f"Do not imply a previous relationship. Also write {'no follow-ups' if not follow_ups else f'up to {follow_ups} brief follow-ups that may use {{name}} and {{company}}'}.{note}", {
                          **business_context(ctx.db), "angle": angle, **more, "appointment": ctx.industry.appointment_label,
                          "leads": [{"lead_id": str(x.id), "company": x.name, "segment": (s := ctx.industry.segment(x.category)) and s.label, "pains": s.pains if s else [], "area": x.locality,
                                     "contact": next(({"name": c.name, "role": c.role} for c in x.contacts if c.email == x.email), {}),
                                     "evidence": [e.claim for e in x.evidence if e.kind in ("signal", "property")]} for x in leads]}, content.EmailBatch)


def create_email_campaign(ctx: ToolContext, a: CreateEmailCampaign) -> dict[str, Any]:
    pool = _leads(ctx, a.lead_ids) if a.lead_ids else list(ctx.db.scalars(select(Lead).where(Lead.run_id == ctx.run_id, Lead.score >= a.min_score).order_by(Lead.score.desc()).limit(25)))
    leads, skipped = [], 0
    from growthos.services.messaging import check_contact_allowed

    for x in pool:
        try:
            if x.type != "b2b" or not x.email or x.email_status not in ("valid", "accept_all"):
                raise Invalid("no usable email")
            check_contact_allowed(ctx.db, x, "email", x.email)
            leads.append(x)
        except DomainError:
            skipped += 1
    if not leads:
        raise Invalid("None of these leads has a verified work email. Enrich contacts first or choose others.")
    batch = write_emails(ctx, leads, a.angle)
    drafts = {e.lead_id: e for e in batch.emails}
    chosen = [x for x in leads if str(x.id) in drafts]
    if not chosen:
        raise Invalid("No emails were written. Try again.")
    first = drafts[str(chosen[0].id)]
    c = camp.create_campaign(ctx.db, name=a.name, channel="email", segment="b2b", rationale=a.angle, run_id=ctx.run_id, audience={"recipients": len(chosen)},
                             content={"subject": first.subject, "body": first.body, "follow_ups": [f.model_dump() for f in batch.follow_ups]})
    for x in chosen:
        camp.add_email_draft(ctx.db, c, x, drafts[str(x.id)].subject, drafts[str(x.id)].body)
    ctx.note(f"Wrote {len(chosen)} personalised emails", f"{skipped} leads skipped: no usable email or opted out" if skipped else "", campaign_id=str(c.id))
    return {"campaign_id": str(c.id), "emails": len(chosen), "skipped": skipped, "status": "draft"}


class CreateReferral(Args):
    """Draft a referral programme for past customers. The reward is the owner's decision, so propose a modest one."""
    name: str = Field(max_length=100)
    angle: str = Field(max_length=300)


def create_referral(ctx: ToolContext, a: CreateReferral) -> dict[str, Any]:
    body = ctx.write("referral", f"Write a referral programme. {STYLE} Propose a modest reward paid only after a completed sale, with clear terms.", {**business_context(ctx.db), "angle": a.angle}, content.ReferralContent)
    c = camp.create_campaign(ctx.db, name=a.name, channel="referral", segment="b2c", content=body.model_dump(), rationale=a.angle, run_id=ctx.run_id)
    ctx.note(f"Drafted a referral programme: {c.name}", campaign_id=str(c.id))
    return {"campaign_id": str(c.id), "status": "draft"}


class CreateSocial(Args):
    """Plan organic Facebook and Instagram posts and reels: captions, hashtags, AI-made pictures and videos in the brand's colours, and posting times. After approval they are published automatically at those times."""
    name: str = Field(max_length=100)
    theme: str = Field(max_length=300, description="What these posts should help with, and for whom")
    posts: int = Field(default=4, ge=1, le=12)
    posts_per_week: int = Field(default=4, ge=1, le=14)
    reels: int = Field(default=1, ge=0, le=3, description="How many of the posts should be short videos")
    platforms: list[Literal["facebook", "instagram"]] = Field(default=["facebook", "instagram"], min_length=1, max_length=2)
    landing_page_id: str = ""


def create_social(ctx: ToolContext, a: CreateSocial) -> dict[str, Any]:
    page = get_or_404(ctx.db, LandingPage, a.landing_page_id, "Landing page").id if a.landing_page_id else social.landing_page(ctx.db)
    plan, usage = social.write_plan(ctx.db, ctx.llm, theme=a.theme, count=a.posts, reels=a.reels, platforms=list(a.platforms))
    ctx.account(usage)
    c = social.create_plan(ctx.db, name=a.name, theme=plan.theme, posts=plan.posts, per_week=a.posts_per_week, rationale=a.theme, landing_page_id=page, run_id=ctx.run_id)
    rows = social.posts_of(ctx.db, c.id)
    videos = sum(p.format == "reel" for p in plan.posts)
    ctx.note(f"Prepared {len(plan.posts)} posts for Facebook and Instagram", f"With pictures{f' and {videos} reel' + ('s' if videos > 1 else '') if videos else ''}, captions and posting times", campaign_id=str(c.id))
    return {"campaign_id": str(c.id), "status": "draft", "posts": [{"platform": p.platform, "format": p.format, "at": p.scheduled_at, "caption": p.caption[:120]} for p in rows]}


class CreateRequestedPost(Args):
    """Prepare one particular Facebook or Instagram post that the owner asked for, with their words, place and time. Use this instead of create_social_posts whenever the owner says what a post should say or show."""
    request: str = Field(min_length=3, max_length=2000, description="The owner's instruction for this post, word for word, including where and when to post it")


def create_requested(ctx: ToolContext, a: CreateRequestedPost) -> dict[str, Any]:
    made = requested_post.prepare(ctx.db, ctx.llm, request=a.request, run_id=ctx.run_id, account=ctx.account)
    rows = social.posts_of(ctx.db, made.campaign.id)
    ctx.note("Prepared the post you asked for", rows[0].caption[:140], campaign_id=str(made.campaign.id))
    return {"campaign_id": str(made.campaign.id), "status": "draft", "goes_out": "as soon as it is approved" if made.campaign.content["timing"] == "now" else rows[0].scheduled_at,
            "posts": [{"platform": p.platform, "format": p.format, "caption": p.caption[:300]} for p in rows]}


class ReviewSocial(Args):
    """See how Facebook and Instagram are doing: each post, each paid audience and each advert, with the changes already made automatically."""


def review_social(ctx: ToolContext, a: ReviewSocial) -> dict[str, Any]:
    from growthos.services import social_report

    r = social_report.results(ctx.db, 30)
    ctx.note("Reviewed Facebook and Instagram", f"{r['totals']['reach']:,} people reached and {r['totals']['leads']} leads in 30 days")
    return {k: r[k] for k in ("totals", "organic", "paid", "best_posts", "campaigns", "changes")}


class TuneMetaAds(Args):
    """Improve live Facebook and Instagram adverts now, inside the owner's standing permission: pause weak adverts and audiences, move budget to better ones, and grow campaigns that meet the target cost. Does nothing without that permission. Each campaign is adjusted at most once a day."""


def tune_meta_ads(ctx: ToolContext, a: TuneMetaAds) -> dict[str, Any]:
    if autopilot.permission(ctx.db) is None:
        raise Invalid("The owner has not given a standing permission for changing live adverts. They can turn it on under Facebook & Instagram, Autopilot.")
    n = autopilot.tune_all(ctx.db)
    ctx.note(f"Made {n} change{'s' if n != 1 else ''} to live adverts" if n else "No adverts needed changing")
    return {"changes_made": n}


class ProposeExperiment(Args):
    """Set up a comparison between two or more campaigns that differ in one thing only. Create it first, then pass its id when drafting each variant."""
    name: str = Field(max_length=120)
    hypothesis: str = Field(max_length=400)
    dimension: Literal["audience", "message", "creative", "channel"]


def propose_experiment(ctx: ToolContext, a: ProposeExperiment) -> dict[str, Any]:
    x = Experiment(org_id=org_of(ctx.db), name=a.name, hypothesis=a.hypothesis, dimension=a.dimension, status="running", created_at=now(ctx.db))
    ctx.db.add(x)
    ctx.db.flush()
    return {"experiment_id": str(x.id), "needs": f"about {x.min_sample} clicks per variant before comparing"}


class RequestApproval(Args):
    """Ask the owner to approve launching a campaign or publishing a page. This is the only way anything goes live."""
    kind: Literal["campaign", "page"]
    id: str


def request_approval(ctx: ToolContext, a: RequestApproval) -> dict[str, Any]:
    subject = get_or_404(ctx.db, Campaign if a.kind == "campaign" else LandingPage, a.id, a.kind.title())
    ap = camp.request_approval(ctx.db, subject, run_id=ctx.run_id)
    ctx.note(f"Waiting for your approval: {ap.title}", ap.summary, approval_id=str(ap.id))
    return {"approval_id": str(ap.id), "status": ap.status}


class LaunchApproved(Args):
    """Launch a campaign the owner has already approved. Approved items normally launch by themselves; use this only if one did not."""
    campaign_id: str


def launch_approved(ctx: ToolContext, a: LaunchApproved) -> dict[str, Any]:
    ap = ctx.db.scalar(select(Approval).where(Approval.subject_id == uuid.UUID(a.campaign_id), Approval.kind == "launch_campaign").order_by(Approval.created_at.desc()).limit(1))
    if ap is None:
        raise Invalid("No approval has been requested for this campaign")
    done = camp.execute_approval(ctx.db, ap.id)
    return {"status": done.status, "result": dict(done.result)}


# ---------------------------------------------------------------- conversion and learning


class QualifyLead(Args):
    """Re-check a lead with everything known now and move it to Qualified if the rules allow."""
    lead_id: str


def qualify_lead(ctx: ToolContext, a: QualifyLead) -> dict[str, Any]:
    lead = score_lead(ctx.db, _leads(ctx, [a.lead_id])[0])
    if lead.intent == "stated" and lead.score >= analytics.QUALIFIED_AT:
        move_stage(ctx.db, lead, "qualified", actor="agent", forward_only=True)
    return {**brief(lead), "missing": lead.score_detail["missing"], "next_action": lead.score_detail["next_action"]}


class ScheduleFollowUp(Args):
    """Schedule one WhatsApp or email follow-up to a customer who already contacted the business and opted in."""
    lead_id: str
    channel: Literal["whatsapp", "email"]
    after_days: int = Field(ge=1, le=30)
    message: str = Field(min_length=10, max_length=800)


def schedule_follow_up(ctx: ToolContext, a: ScheduleFollowUp) -> dict[str, Any]:
    lead = _leads(ctx, [a.lead_id])[0]
    if not get_org(ctx.db).settings.get("auto_follow_up", True):
        raise Invalid("The owner has turned automatic follow-ups off")
    if lead.intent == "none" or not has_consent(ctx.db, lead.id, a.channel):
        raise Invalid("Follow-ups are only for customers who contacted us and opted in on this channel")
    followups.schedule(ctx.db, lead_id=lead.id, channel=a.channel, step=1, due_at=now(ctx.db) + timedelta(days=a.after_days), body=a.message)
    activity(ctx.db, "follow_up", f"Follow-up planned in {a.after_days} days", lead_id=lead.id, actor="agent", body=a.message)
    return {"scheduled": True}


class FindSlots(Args):
    """List free appointment times."""
    days: int = Field(default=7, ge=1, le=14)


def find_slots(ctx: ToolContext, a: FindSlots) -> dict[str, Any]:
    return {"slots": appointments.available_slots(ctx.db, days=a.days, limit=20)}


class BookAppointment(Args):
    """Book an appointment a customer has explicitly agreed to."""
    lead_id: str
    start: datetime


def book_appointment(ctx: ToolContext, a: BookAppointment) -> dict[str, Any]:
    lead = _leads(ctx, [a.lead_id])[0]
    if lead.intent != "stated":
        raise Invalid("Only book for customers who asked for an appointment")
    ap = appointments.book(ctx.db, lead, a.start, key=f"agent:{ctx.run_id}:{lead.id}:{a.start.isoformat()}")
    return {"appointment_id": str(ap.id), "status": ap.status}


class ReviewPerformance(Args):
    """Review leads, cost, revenue and results by campaign, channel and area."""
    days: int = Field(default=30, ge=7, le=180)


def review_performance(ctx: ToolContext, a: ReviewPerformance) -> dict[str, Any]:
    r = analytics.report(ctx.db, a.days)
    t = r["totals"]
    ctx.note("Reviewed results", f"{t['qualified']} qualified leads and {t['won']} sales in {a.days} days")
    return {k: r[k] for k in ("days", "totals", "campaigns", "channels", "areas", "segments", "attribution")}


class RecommendActions(Args):
    """Turn measured results into recommendations for the owner, including budget changes."""


def recommend_actions(ctx: ToolContext, a: RecommendActions) -> dict[str, Any]:
    recs = optimiser.generate(ctx.db, ctx.run_id)
    ctx.note(f"Prepared {len(recs)} recommendations" if recs else "No changes recommended yet")
    return {"recommendations": [{"title": r.title, "rationale": r.rationale, "data_quality": r.data_quality} for r in recs]}


CORE_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("search_business_knowledge", "Reviewing your business", SearchKnowledge, search_knowledge),
    ToolSpec("update_plan", "Updating the plan", UpdatePlan, update_plan, "write"),
    ToolSpec("save_lesson", "Remembering what worked", SaveLesson, save_lesson, "write"),
    ToolSpec("research_market", "Researching search demand", ResearchMarket, research_market, providers=("google_ads",)),
    ToolSpec("analyse_areas", "Comparing areas", AnalyseAreas, analyse_areas, "write"),
    ToolSpec("discover_businesses", "Finding businesses", DiscoverBusinesses, discover_businesses, "write", ("google_places",), nominal_cost=Decimal("3.10")),
    ToolSpec("research_websites", "Reading company websites", ResearchWebsites, research_websites, "write", ("website",), timeout_s=240, attempts=1),
    ToolSpec("enrich_contacts", "Finding decision-makers", EnrichContacts, enrich_contacts, "write", ("apollo", "hunter"), timeout_s=240, attempts=1, nominal_cost=Decimal("11.50")),
    ToolSpec("score_leads", "Scoring prospects", ScoreLeads, score_leads, "write", timeout_s=180),
    ToolSpec("list_leads", "Looking at your leads", ListLeads, list_leads),
    ToolSpec("create_strategy", "Planning the strategy", CreateStrategy, create_strategy, "write", timeout_s=180),
    ToolSpec("create_page", "Writing a page", CreatePage, create_page, "write", timeout_s=180),
    ToolSpec("create_ad_campaign", "Drafting an ad campaign", CreateAdCampaign, create_ad_campaign, "write", timeout_s=180),
    ToolSpec("create_email_campaign", "Writing personal emails", CreateEmailCampaign, create_email_campaign, "write", timeout_s=240),
    ToolSpec("create_referral_campaign", "Drafting a referral programme", CreateReferral, create_referral, "write", timeout_s=180),
    ToolSpec("create_social_posts", "Preparing posts and reels", CreateSocial, create_social, "write", timeout_s=300, attempts=1),
    ToolSpec("create_requested_post", "Preparing your post", CreateRequestedPost, create_requested, "write", timeout_s=180, attempts=1),
    ToolSpec("propose_experiment", "Setting up a comparison", ProposeExperiment, propose_experiment, "write"),
    ToolSpec("request_approval", "Asking for your approval", RequestApproval, request_approval, "write"),
    ToolSpec("launch_approved_campaign", "Launching an approved campaign", LaunchApproved, launch_approved, "external", attempts=1, timeout_s=120),
    ToolSpec("qualify_lead", "Qualifying a lead", QualifyLead, qualify_lead, "write"),
    ToolSpec("schedule_follow_up", "Planning a follow-up", ScheduleFollowUp, schedule_follow_up, "write"),
    ToolSpec("find_appointment_slots", "Checking the calendar", FindSlots, find_slots, providers=("google_calendar",)),
    ToolSpec("book_appointment", "Booking an appointment", BookAppointment, book_appointment, "write", ("google_calendar",), attempts=1),
    ToolSpec("review_performance", "Reviewing results", ReviewPerformance, review_performance),
    ToolSpec("review_social_media", "Reviewing Facebook and Instagram", ReviewSocial, review_social),
    ToolSpec("tune_meta_ads", "Improving live adverts", TuneMetaAds, tune_meta_ads, "external", ("meta_ads",), timeout_s=180, attempts=1),
    ToolSpec("recommend_actions", "Preparing recommendations", RecommendActions, recommend_actions, "write"),
)


def tools_for(industry: Industry) -> dict[str, ToolSpec]:
    return {t.name: t for t in (*CORE_TOOLS, *industry.tools)}
