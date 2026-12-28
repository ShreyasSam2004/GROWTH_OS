"""Indicative rooftop-solar maths. Every number used is returned with the result so a customer or
salesperson can see and challenge it."""
import math
from typing import Any

from growthos.core.errors import Invalid
from growthos.core.money import inr

DEFAULT_ASSUMPTIONS: dict[str, Any] = {
    "yield_kwh_per_kw_year": 1450,  # Chennai planning figure; replace with a site-specific value
    "tariff_residential": 7.5,
    "tariff_commercial": 9.5,
    "roof_m2_per_kw": 9.0,
    "usable_roof_share": 0.6,
    "cost_per_kw_residential": 62000,
    "cost_per_kw_commercial": 50000,
    "bill_offset_cap": 0.9,
    "degradation_per_year": 0.007,
    "tariff_growth_per_year": 0.03,
    "subsidy_per_kw_first_2kw": 30000,  # central residential scheme; eligibility must be confirmed
    "subsidy_third_kw": 18000,
    "life_years": 25,
}
DISCLAIMER = ("Indicative only. Final size, price and savings depend on a site survey, shading, your sanctioned "
              "load and current tariffs. Subsidy eligibility must be confirmed.")


def subsidy(kw: float, a: dict[str, Any]) -> float:
    return min(kw, 2) * a["subsidy_per_kw_first_2kw"] + max(0.0, min(kw, 3) - 2) * a["subsidy_third_kw"]


def compute(inputs: dict[str, Any], assumptions: dict[str, Any]) -> dict[str, Any]:
    a = {**DEFAULT_ASSUMPTIONS, **{k: v for k, v in assumptions.items() if k in DEFAULT_ASSUMPTIONS}}
    try:
        bill = float(inputs.get("monthly_bill") or 0)
        roof_m2 = float(inputs.get("roof_area_sqft") or 0) * 0.092903
    except (TypeError, ValueError) as e:
        raise Invalid("Enter the monthly bill and roof area as numbers") from e
    if not math.isfinite(bill) or not math.isfinite(roof_m2) or not 0 < bill <= 50_000_000 or not 0 <= roof_m2 <= 500_000:
        raise Invalid("Enter a monthly electricity bill greater than zero")
    commercial = str(inputs.get("property_type", "home")).lower() not in ("home", "house", "residential", "apartment")
    tariff = a["tariff_commercial" if commercial else "tariff_residential"]
    yearly_use = bill / tariff * 12
    by_use = yearly_use * a["bill_offset_cap"] / a["yield_kwh_per_kw_year"]
    by_roof = roof_m2 * a["usable_roof_share"] / a["roof_m2_per_kw"] if roof_m2 else None
    kw = max(1.0, math.floor(min(by_use, by_roof if by_roof is not None else by_use) * 2) / 2)
    if by_roof is not None and by_roof < 1:
        raise Invalid("That roof area looks too small for a 1 kW system. A site visit can confirm your options.")
    generation = kw * a["yield_kwh_per_kw_year"]
    yearly_saving = min(generation, yearly_use) * tariff
    cost = kw * a["cost_per_kw_commercial" if commercial else "cost_per_kw_residential"]
    sub = 0.0 if commercial else subsidy(kw, a)
    net, saved, payback = cost - sub, 0.0, None
    for year in range(1, int(a["life_years"]) + 1):
        gain = yearly_saving * (1 - a["degradation_per_year"]) ** (year - 1) * (1 + a["tariff_growth_per_year"]) ** (year - 1)
        if payback is None and saved + gain >= net:
            payback = round(year - 1 + (net - saved) / gain, 1)
        saved += gain
    missing = [] if by_roof is not None else ["Roof area not given, so the size is based on electricity use alone"]
    return {
        "headline": f"About {kw:g} kW, saving roughly {inr(round(yearly_saving / 12, -2))} a month",
        "figures": [
            {"label": "System size", "value": f"{kw:g} kW"},
            {"label": "Yearly generation", "value": f"{generation:,.0f} kWh"},
            {"label": "Yearly saving", "value": inr(round(yearly_saving, -2))},
            {"label": "Indicative cost", "value": inr(cost)},
            {"label": "Possible subsidy", "value": inr(sub) if sub else "Not applicable"},
            {"label": "Payback", "value": f"{payback} years" if payback else "Over 25 years"},
        ],
        "raw": {"kw": kw, "generation_kwh": round(generation), "yearly_saving": round(yearly_saving), "cost": round(cost),
                "subsidy": round(sub), "payback_years": payback, "limited_by": "roof" if by_roof is not None and by_roof < by_use else "usage"},
        "assumptions": [
            {"label": "Tariff", "value": f"₹{tariff}/kWh"},
            {"label": "Yield", "value": f"{a['yield_kwh_per_kw_year']} kWh per kW per year"},
            {"label": "Installed cost", "value": f"₹{a['cost_per_kw_commercial' if commercial else 'cost_per_kw_residential']:,}/kW"},
            {"label": "Tariff growth", "value": f"{a['tariff_growth_per_year']:.0%} a year"},
        ],
        "missing": missing, "disclaimer": DISCLAIMER,
    }


def capacity_from_roof(roof_m2: float, a: dict[str, Any]) -> float:
    return round(roof_m2 * a["usable_roof_share"] / a["roof_m2_per_kw"], 1)
