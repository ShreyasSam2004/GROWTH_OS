"use client";

import "leaflet/dist/leaflet.css";

import L from "leaflet";
import { useEffect, useRef } from "react";

import type { Area, Business, Layers, Property } from "@/app/(app)/discover/discover";
import { words } from "@/lib/format";

const TILES = process.env.NEXT_PUBLIC_MAP_TILES ?? "https://tile.openstreetmap.org/{z}/{x}/{y}.png";

/** Names come from outside sources, so tooltips are built as text and never as HTML. */
function tip(title: string, ...rest: string[]) {
  const el = document.createElement("div");
  const b = el.appendChild(document.createElement("strong"));
  b.textContent = title;
  for (const r of rest.filter(Boolean)) el.appendChild(document.createElement("div")).textContent = r;
  return el;
}

export default function OpportunityMap({ areas, properties, businesses, layers, selected, onSelect }: { areas: Area[]; properties: Property[]; businesses: Business[]; layers: Layers; selected: string | null; onSelect: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const drawn = useRef<L.LayerGroup | null>(null);
  const fitted = useRef("");

  useEffect(() => {
    if (!box.current) return;
    const m = L.map(box.current, { scrollWheelZoom: false, preferCanvas: false }).setView([13.05, 80.21], 11);
    L.tileLayer(TILES, { maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' }).addTo(m);
    m.attributionControl.setPrefix(false);
    drawn.current = L.layerGroup().addTo(m);
    map.current = m;
    return () => {
      m.remove();
      map.current = null;
      fitted.current = "";
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    const g = drawn.current;
    if (!m || !g) return;
    g.clearLayers();
    if (layers.areas)
      for (const a of areas) {
        const on = a.id === selected;
        L.circle([a.lat, a.lng], { radius: 900 + a.score * 7, color: "#14573f", weight: on ? 3 : 1, fillColor: "#14573f", fillOpacity: 0.08 + (a.score / 100) * 0.25 })
          .bindTooltip(tip(a.name, `Score ${a.score}, ${a.confidence}% data confidence`))
          .on("click", () => onSelect(a.id))
          .addTo(g);
      }
    if (layers.properties)
      for (const p of properties) {
        L.circleMarker([p.lat, p.lng], { radius: 4, color: "#ffffff", weight: 1, fillColor: "#257de0", fillOpacity: 0.95 })
          .bindTooltip(tip(p.label, p.data.footprint_m2 ? `Footprint about ${p.data.footprint_m2} m²` : "", p.data.indicative_kw ? `Room for about ${p.data.indicative_kw} kW, indicative` : "", "Occupier not known"))
          .addTo(g);
      }
    if (layers.businesses)
      for (const b of businesses) {
        L.circleMarker([b.lat, b.lng], { radius: 7, color: "#ffffff", weight: 2, fillColor: "#f47230", fillOpacity: 1 })
          .bindTooltip(tip(b.name, `${words(b.category)}, ${b.locality}`, `Fit score ${b.score}`))
          .addTo(g);
      }
    const points = [...areas, ...businesses].map((p) => [p.lat, p.lng] as [number, number]);
    const key = `${areas.length}:${businesses.length}`;
    if (points.length && fitted.current !== key) {
      m.fitBounds(L.latLngBounds(points), { padding: [24, 24], maxZoom: 13 });
      fitted.current = key;
    }
  }, [areas, properties, businesses, layers, selected, onSelect]);

  return <div ref={box} className="h-full w-full" role="region" aria-label="Map of areas and businesses. The same information is listed below." />;
}
