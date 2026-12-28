"""Property data sources for the solar module."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from growthos.adapters.registry import KEY, Provider, add_provider
from growthos.adapters.simulated import Sim, rng
from growthos.core.errors import ProviderError
from growthos.core.http import USER_AGENT, request_json


@dataclass
class Roof:
    coverage: str  # available | unavailable
    roof_m2: float | None = None
    max_array_m2: float | None = None
    max_kw: float | None = None
    yearly_kwh: float | None = None
    quality: str = ""
    captured: str = ""


@dataclass
class Footprint:
    ref: str
    label: str
    lat: float
    lng: float
    area_m2: float
    kind: str


class RoofAdapter(Protocol):
    def roof(self, lat: float, lng: float) -> Roof: ...


class GoogleSolar:
    simulated = False

    def __init__(self, creds: dict[str, Any]) -> None:
        self.c = creds

    def roof(self, lat: float, lng: float) -> Roof:
        try:
            d = request_json("Google Solar", "GET", "https://solar.googleapis.com/v1/buildingInsights:findClosest", params={
                "location.latitude": lat, "location.longitude": lng, "requiredQuality": "BASE", "key": self.c["api_key"]})
        except ProviderError as e:
            if e.details.get("http_status") == 404:
                return Roof("unavailable")
            raise
        p = d.get("solarPotential", {})
        best: dict[str, Any] = max(p.get("solarPanelConfigs", []), key=lambda c: c.get("panelsCount", 0), default={})
        date = d.get("imageryDate", {})
        return Roof("available", (p.get("wholeRoofStats") or {}).get("areaMeters2"), p.get("maxArrayAreaMeters2"),
                    round(p.get("maxArrayPanelsCount", 0) * p.get("panelCapacityWatts", 0) / 1000, 1) or None,
                    best.get("yearlyEnergyDcKwh"), d.get("imageryQuality", ""), f"{date.get('year', '')}-{date.get('month', 0):02d}" if date else "")


class SimSolar(Sim):
    def roof(self, lat: float, lng: float) -> Roof:
        r = rng("roof", round(lat, 4), round(lng, 4))
        if r.random() < .2:
            return Roof("unavailable")
        area = round(r.uniform(350, 4200))
        kw = round(area * .6 / 9, 1)
        return Roof("available", area, round(area * .6), kw, round(kw * 1450), "SIMULATED", "")


class Overpass:
    """OpenStreetMap building footprints. Areas are measured from mapped outlines; coverage is uneven."""

    simulated = False

    def __init__(self, _creds: dict[str, Any]) -> None:
        pass

    def buildings(self, lat: float, lng: float, radius: int, limit: int) -> list[Footprint]:
        q = (f"[out:json][timeout:20];way[building](around:{int(radius)},{float(lat)},{float(lng)});out tags geom {int(limit)};")
        d = request_json("OpenStreetMap", "POST", "https://overpass-api.de/api/interpreter", data={"data": q},
                         headers={"User-Agent": USER_AGENT}, timeout=30, attempts=2)
        out = []
        for w in d.get("elements", []):
            pts = [(g["lat"], g["lon"]) for g in w.get("geometry", [])]
            if len(pts) < 4:
                continue
            tags = w.get("tags", {})
            # Named businesses keep their name; anything else stays an anonymous building.
            label = tags.get("name", "") if tags.get("building") not in ("house", "residential", "detached") else ""
            out.append(Footprint(f"osm:way/{w['id']}", label or "Unnamed building", sum(p[0] for p in pts) / len(pts),
                                 sum(p[1] for p in pts) / len(pts), round(polygon_m2(pts)), tags.get("building", "yes")))
        return out


class SimOverpass(Sim):
    def buildings(self, lat: float, lng: float, radius: int, limit: int) -> list[Footprint]:
        r = rng("osm", round(lat, 3), round(lng, 3))
        out = []
        for _i in range(min(limit, r.randrange(14, 40))):
            big = r.random() < .25
            out.append(Footprint(f"sim:way/{r.randrange(10**8)}", "Unnamed building", lat + r.uniform(-.008, .008), lng + r.uniform(-.008, .008),
                                 round(r.uniform(700, 4800) if big else r.uniform(70, 260)), "industrial" if big else "house"))
        return out


def polygon_m2(pts: list[tuple[float, float]]) -> float:
    """Shoelace area on a local flat projection: accurate for building-sized shapes."""
    from math import cos, radians
    lat0 = radians(pts[0][0])
    xy = [((lng - pts[0][1]) * 111_320 * cos(lat0), (lat - pts[0][0]) * 110_574) for lat, lng in pts]
    closed = [*xy, xy[0]]
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(closed, closed[1:], strict=False))) / 2


add_provider(Provider("google_solar", "Google Solar", "Property data", "Roof size and solar potential where Google has coverage", (KEY,),
                      ("Solar API enabled", "Billing enabled"), "https://developers.google.com/maps/documentation/solar/building-insights",
                      GoogleSolar, SimSolar, Decimal("0.90"), lambda a: f"API works: coverage in Chennai centre is {a.roof(13.0604, 80.2496).coverage}",
                      module="solar"))
add_provider(Provider("openstreetmap", "OpenStreetMap", "Property data", "Mapped building outlines", (), ("None. Attribution is shown on the map",),
                      "https://www.openstreetmap.org/copyright", Overpass, SimOverpass, module="solar", needs_credentials=False))
