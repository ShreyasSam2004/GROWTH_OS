"""Rooftop solar extension: property intelligence, estimates and suitability. Removing this module from
INDUSTRY_MODULES leaves the rest of GrowthOS working."""
from typing import Any

from pydantic import Field
from sqlalchemy import select

from growthos.adapters.geo import neighbourhoods
from growthos.adapters.registry import get_adapter, is_connected
from growthos.agent.registry import Args, ToolContext, ToolSpec
from growthos.core.db import now, org_of
from growthos.core.errors import DomainError, Invalid
from growthos.core.money import inr
from growthos.industries.base import Estimator, EstimatorField, Industry, Segment, register
from growthos.industries.solar import sources  # noqa: F401  registers providers
from growthos.industries.solar.estimate import DEFAULT_ASSUMPTIONS, capacity_from_roof, compute
from growthos.models import MarketArea, PropertyAssessment
from growthos.services.common import get_org
from growthos.services.leads import add_evidence


def assumptions(ctx: ToolContext) -> dict[str, Any]:
    return {**DEFAULT_ASSUMPTIONS, **(get_org(ctx.db).settings.get("assumptions") or {})}


class ScanAreas(Args):
    """Compare neighbourhoods for rooftop solar using mapped building outlines. Produces an opportunity map. Holds buildings, never residents."""
    city: str = Field(max_length=80)
    areas: list[str] = Field(default_factory=list, max_length=12, description="Leave empty to scan the city's main areas")


def scan_areas(ctx: ToolContext, a: ScanAreas) -> dict[str, Any]:
    osm = get_adapter(ctx.db, "openstreetmap")
    options = [n for n in neighbourhoods(a.city) if not a.areas or n[0] in a.areas]
    if not options:
        raise Invalid("None of those areas are known in this city")
    assume, rows = assumptions(ctx), []
    for name, lat, lng, segment in options:
        ctx.check_time()
        missing = ["Occupancy, bills and existing solar are not known from maps"]
        try:
            buildings = osm.buildings(lat, lng, 700, 60)
        except DomainError as e:
            buildings = []
            missing.append(f"Building data unavailable: {e.message}")
        homes = [b for b in buildings if b.area_m2 < 400]
        large = [b for b in buildings if b.area_m2 >= 400]
        focus = homes if segment == "residential" else large
        roof = sum(b.area_m2 for b in focus)
        kw = capacity_from_roof(roof, assume)
        if not focus:
            missing.append("No suitable building outlines are mapped here")
        # Density of usable roofs, capped. A relative ranking, not a sales forecast.
        score = min(95, round(30 + min(40, len(focus) * 1.6) + min(25, kw / (12 if segment == "residential" else 90)))) if focus else 0
        area = ctx.db.scalar(select(MarketArea).where(MarketArea.name == name, MarketArea.segment == segment)) or MarketArea(org_id=org_of(ctx.db), name=name, segment=segment)
        area.lat, area.lng, area.score, area.missing = lat, lng, score, missing
        area.confidence = min(75, 25 + len(focus) * 2) if focus else 0
        area.source = "Simulated building data" if osm.simulated else "OpenStreetMap contributors"
        area.signals = [{"label": "Buildings sampled", "value": str(len(focus))}, {"label": "Roof area sampled", "value": f"{roof:,.0f} m²"},
                        {"label": "Indicative potential", "value": f"{kw:,.0f} kW"}] if focus else []
        area.detail = {"kw": kw, "roof_m2": round(roof), "method": f"{assume['usable_roof_share']:.0%} of roof usable, {assume['roof_m2_per_kw']} m² per kW"}
        area.retrieved_at = now(ctx.db)
        ctx.db.add(area)
        for b in sorted(focus, key=lambda b: -b.area_m2)[:12]:
            if ctx.db.scalar(select(PropertyAssessment.id).where(PropertyAssessment.module == "solar", PropertyAssessment.ref == b.ref)):
                continue
            ctx.db.add(PropertyAssessment(org_id=org_of(ctx.db), module="solar", ref=b.ref, label="Residential rooftop" if segment == "residential" else b.label, segment=segment,
                                          area_name=name, lat=b.lat, lng=b.lng, coverage="partial", source=area.source,
                                          data={"footprint_m2": b.area_m2, "indicative_kw": capacity_from_roof(b.area_m2, assume), "basis": "building outline"}))
        rows.append(area)
    ctx.db.flush()
    rows.sort(key=lambda x: -x.score)
    best = [x.name for x in rows if x.segment == "residential"][:3]
    ctx.note(f"Mapped solar potential in {len(rows)} areas", f"Best residential areas to market in: {', '.join(best)}" if best else "")
    return {"areas": [{"name": x.name, "segment": x.segment, "score": x.score, "confidence": x.confidence, "indicative_kw": x.detail.get("kw"), "missing": x.missing} for x in rows]}


class AssessRooftops(Args):
    """Check rooftop size and solar potential for business leads that have a location. Reports clearly where there is no coverage."""
    lead_ids: list[str] = Field(min_length=1, max_length=40)


def assess_rooftops(ctx: ToolContext, a: AssessRooftops) -> dict[str, Any]:
    from growthos.agent.tools import _leads

    if not is_connected(ctx.db, "google_solar"):
        get_adapter(ctx.db, "google_solar")  # raises the standard "not connected" error
    solar, out, covered = get_adapter(ctx.db, "google_solar"), [], 0
    source = "Simulated rooftop data" if solar.simulated else "Google Solar API"
    for lead in _leads(ctx, a.lead_ids):
        ctx.check_time()
        if lead.type != "b2b" or lead.lat is None or lead.lng is None:
            continue
        ctx.pay("google_solar", "building_insights")
        r = solar.roof(lead.lat, lead.lng)
        ref = f"lead:{lead.id}"
        row = ctx.db.scalar(select(PropertyAssessment).where(PropertyAssessment.module == "solar", PropertyAssessment.ref == ref)) or PropertyAssessment(
            org_id=org_of(ctx.db), module="solar", ref=ref, lead_id=lead.id, segment="commercial")
        row.label, row.area_name, row.lat, row.lng, row.coverage, row.source = lead.name, lead.locality, lead.lat, lead.lng, r.coverage, source
        row.data = {k: v for k, v in vars(r).items() if v is not None and k != "coverage"}
        ctx.db.add(row)
        if r.coverage == "available" and r.max_kw:
            covered += 1
            lead.attributes = {**lead.attributes, "roof_m2": r.roof_m2, "solar_kw": r.max_kw, "roof_source": source}
            add_evidence(ctx.db, lead, "property", f"Roof of about {r.roof_m2:,.0f} m² could hold up to {r.max_kw:,.0f} kW", source, confidence=70, verification="modelled from imagery")
            out.append({"id": str(lead.id), "roof_m2": r.roof_m2, "kw": r.max_kw})
        else:
            lead.attributes = {**lead.attributes, "roof_coverage": "unavailable"}
            out.append({"id": str(lead.id), "coverage": "unavailable"})
    ctx.db.flush()
    ctx.note(f"Checked {len(out)} commercial rooftops", f"{covered} have data. {len(out) - covered} are outside coverage and need a manual roof size" if len(out) > covered else f"All {covered} have data")
    return {"results": out}


def suitability(attrs: dict[str, Any], kind: str) -> tuple[float | None, str]:
    kw = attrs.get("solar_kw")
    if isinstance(kw, int | float):
        return min(1.0, max(.2, kw / 150)), f"Roof could hold up to {kw:,.0f} kW of solar"
    est = attrs.get("estimate")
    if isinstance(est, dict) and est.get("kw"):
        payback = est.get("payback_years") or 25
        return max(.2, min(1.0, 1.2 - payback / 12)), f"Estimate suggests {est['kw']:g} kW with payback in about {payback} years"
    try:
        roof, bill = float(attrs.get("roof_area_sqft") or 0) * 0.092903, float(attrs.get("monthly_bill") or 0)
    except (TypeError, ValueError):
        roof = bill = 0
    if roof > 0 and kind == "b2b":
        size = capacity_from_roof(roof, DEFAULT_ASSUMPTIONS)
        return min(1.0, max(.2, size / 150)), f"Stated roof area could hold about {size:,.0f} kW of solar"
    if bill > 0:
        return min(1.0, bill / (6000 if kind == "b2c" else 100000)), f"Stated monthly electricity bill of {inr(bill)}"
    return None, ""


B, C = "b2b", "b2c"
register(Industry(
    key="solar", label="Rooftop solar installer",
    segments=(
        Segment("factories", "Factories", B, "factory", ("Plant Manager", "Operations Director", "Owner"), ("High daytime power use", "Tariff increases"), .95),
        Segment("hospitals", "Hospitals", B, "hospital", ("Facilities Manager", "Administrator"), ("Round-the-clock load", "Diesel backup cost"), .85),
        Segment("hotels", "Hotels", B, "hotel", ("General Manager", "Chief Engineer"), ("Air conditioning load",), .85),
        Segment("schools", "Schools and colleges", B, "school", ("Principal", "Correspondent"), ("Tight operating budgets",), .8),
        Segment("warehouses", "Warehouses and cold storage", B, "warehouse", ("Operations Manager",), ("Large unused roofs",), .9),
        Segment("apartments", "Apartment associations", B, "apartment association", ("Association Secretary",), ("Common-area electricity charges",), .75),
        Segment("offices", "Commercial properties", B, "office building", ("Facilities Manager",), ("Rising common-area costs",), .7),
        Segment("homeowners", "Independent homeowners", C, "", (), ("High summer bills", "Unsure whether solar pays off", "Subsidy paperwork"), .9),
    ),
    keywords=("rooftop solar", "solar panel for home", "solar installation", "solar panel price", "on grid solar system"),
    usps=("Site survey before any quote", "Help with net-metering and subsidy paperwork", "Written performance expectations"),
    faqs=(("How much roof space do I need?", "As a planning figure, allow around 9 square metres of clear roof for each kilowatt. A site survey confirms the exact layout."),
          ("Does solar work during a power cut?", "A standard on-grid system switches off during a power cut for safety. A hybrid system with batteries can keep chosen loads running."),
          ("Is there a government subsidy?", "Residential customers may qualify for a central government subsidy. Eligibility and amounts change, so we confirm them before you decide."),
          ("How long does installation take?", "The timeline depends on system size, approvals and net-metering. We give you a written schedule after the site survey.")),
    qualifying=(("monthly_bill", "What is your average monthly electricity bill?", "உங்கள் சராசரி மாத மின் கட்டணம் எவ்வளவு?"),
                ("property_type", "Is this for a home, an apartment or a business?", "இது வீட்டிற்கா, அடுக்குமாடிக்கா, வணிகத்திற்கா?"),
                ("timeline", "When are you hoping to install?", "எப்போது நிறுவ விரும்புகிறீர்கள்?")),
    appointment_label="Site visit", appointment_label_ta="இடப் பார்வை", appointment_minutes=60,
    estimator=Estimator("Solar savings calculator", (
        EstimatorField("monthly_bill", "Monthly electricity bill", unit="₹", default=4000, label_ta="மாத மின் கட்டணம்"),
        EstimatorField("roof_area_sqft", "Clear roof area", unit="sq ft", required=False, label_ta="காலியான கூரை பரப்பளவு"),
        EstimatorField("property_type", "Property", type="select", options=("home", "business"), label_ta="சொத்து வகை")), compute, DEFAULT_ASSUMPTIONS),
    suitability=suitability,
    tools=(ToolSpec("scan_solar_areas", "Mapping solar opportunity", ScanAreas, scan_areas, "write", ("openstreetmap",), timeout_s=300, attempts=1),
           ToolSpec("assess_rooftops", "Checking rooftops", AssessRooftops, assess_rooftops, "write", ("google_solar",), timeout_s=180, attempts=1)),
    capabilities=("opportunity_map",)))

