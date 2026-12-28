"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useState } from "react";
import { cn } from "cn";

import { useApp } from "@/components/app-context";
import { Empty, Load, PageHead, Panel, Score, Tag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { useApi } from "@/lib/api";
import { day, num, plural, words } from "@/lib/format";
import type { Industry } from "@/lib/types";

export type Area = { id: string; name: string; segment: string; lat: number; lng: number; score: number; confidence: number; signals: { label: string; value: string }[]; detail: { kw?: number; roof_m2?: number; method?: string }; missing: string[]; source: string; retrieved_at: string };
export type Property = { id: string; label: string; segment: string; area_name: string; lat: number; lng: number; coverage: string; data: Record<string, string | number>; source: string; lead_id: string | null };
export type Business = { id: string; name: string; category: string; lat: number; lng: number; score: number; stage: string; locality: string };
export type Layers = { areas: boolean; properties: boolean; businesses: boolean };
type Data = { areas: Area[]; properties: Property[]; businesses: Business[] };

const OpportunityMap = dynamic(() => import("@/components/opportunity-map"), { ssr: false, loading: () => <Skeleton className="h-full w-full" /> });
const ask = (objective: string) => `/agent?objective=${encodeURIComponent(objective)}`;

export function Discover() {
  const { settings } = useApp();
  const q = useApi<Data>("/areas");
  const industry = useApi<Industry[]>("/industries").data?.find((i) => i.key === settings.org.industry);
  const mapped = industry?.capabilities.includes("opportunity_map");
  return (
    <>
      <PageHead title="Discover Customers" note={mapped ? "Where demand and suitable buildings are, and the businesses found so far." : "The businesses found so far, and where they are."}>
        <Button nativeButton={false} render={<Link href={ask("Find 25 more businesses that match our ideal customers and score them. Do not draft campaigns yet.")} />}>
          Find more businesses
        </Button>
      </PageHead>
      <Load query={q} rows={8}>
        {(d) => (d.areas.length || d.businesses.length ? <Explorer d={d} mapped={!!mapped} /> : <Nothing />)}
      </Load>
    </>
  );
}

function Nothing() {
  return (
    <Panel>
      <Empty
        title="Nothing discovered yet"
        action={
          <Button nativeButton={false} render={<Link href="/agent" />}>
            Give the agent a goal
          </Button>
        }
      >
        When the agent researches your market, the areas, buildings and businesses it finds appear here on a map with their sources.
      </Empty>
    </Panel>
  );
}

function Explorer({ d, mapped }: { d: Data; mapped: boolean }) {
  const segments = [...new Set(d.areas.map((a) => a.segment))].sort().reverse();
  const [segment, setSegment] = useState(segments[0] ?? "");
  const [layers, setLayers] = useState<Layers>({ areas: true, properties: false, businesses: true });
  const [selected, setSelected] = useState<string | null>(null);
  const areas = d.areas.filter((a) => a.segment === segment);
  const properties = d.properties.filter((p) => !segment || p.segment === segment);
  const area = areas.find((a) => a.id === selected) ?? areas[0];
  const toggles: [keyof Layers, string, number, string][] = [
    ["areas", "Areas", areas.length, "bg-primary/30 ring-1 ring-primary"],
    ["properties", "Buildings", properties.length, "bg-[#257de0]"],
    ["businesses", "Businesses", d.businesses.length, "bg-[#f47230]"],
  ];
  return (
    <div className="space-y-5">
      <div className={cn("grid gap-5", mapped && areas.length > 0 && "lg:grid-cols-[minmax(0,1fr)_22rem]")}>
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 text-sm">
            {segments.length > 1 && (
              <div className="flex rounded-lg border p-0.5" role="group" aria-label="Kind of area">
                {segments.map((s) => (
                  <Button key={s} size="sm" variant={segment === s ? "secondary" : "ghost"} aria-pressed={segment === s} onClick={() => (setSegment(s), setSelected(null))}>
                    {words(s)}
                  </Button>
                ))}
              </div>
            )}
            {toggles
              .filter(([k, , n]) => n > 0 || (k !== "properties" && mapped))
              .map(([k, label, n, swatch]) => (
                <label key={k} className="flex items-center gap-2">
                  <Checkbox checked={layers[k]} onCheckedChange={(v) => setLayers({ ...layers, [k]: v === true })} />
                  <span className={cn("size-2.5 rounded-full", swatch)} aria-hidden />
                  {label} <span className="text-muted-foreground tabular-nums">{num(n)}</span>
                </label>
              ))}
          </div>
          <div className="h-[26rem] border-t sm:h-[32rem]">
            <OpportunityMap areas={areas} properties={properties} businesses={d.businesses} layers={layers} selected={area?.id ?? null} onSelect={setSelected} />
          </div>
        </div>
        {mapped && area && (
          <div className="space-y-5">
            <AreaDetail a={area} />
          </div>
        )}
      </div>
      {areas.length > 0 && <AreaTable areas={areas} selected={area?.id} onSelect={setSelected} />}
      <Businesses rows={d.businesses} />
      {mapped && (
        <p className="max-w-[80ch] text-xs text-muted-foreground">
          Map data describes buildings, not people. It does not show who lives or works there, their electricity bill, or whether they already have solar. To reach homeowners, advertise in an area and let interested people contact you.
        </p>
      )}
    </div>
  );
}

function AreaDetail({ a }: { a: Area }) {
  return (
    <Panel title={a.name} note={`${words(a.segment)} opportunity`} action={<Score value={a.score} confidence={a.confidence} />}>
      <dl className="space-y-2 text-sm">
        {a.signals.map((s) => (
          <div key={s.label} className="flex justify-between gap-4">
            <dt className="text-muted-foreground">{s.label}</dt>
            <dd className="text-right font-medium tabular-nums">{s.value}</dd>
          </div>
        ))}
      </dl>
      {a.detail.method && <p className="mt-3 text-xs text-muted-foreground">Based on {a.detail.method}. Change these in Settings.</p>}
      {a.missing.length > 0 && <p className="mt-3 rounded-lg bg-attention-soft px-3 py-2 text-xs text-attention">{a.missing.join(". ")}.</p>}
      <p className="mt-3 text-xs text-muted-foreground">
        {a.source}, {day(a.retrieved_at)}
      </p>
      <Button className="mt-4 w-full" variant="outline" nativeButton={false} render={<Link href={ask(a.segment === "residential" ? `Draft a campaign to bring in enquiries from homeowners in ${a.name}, with a page for that area.` : `Find commercial prospects in ${a.name} and draft a personal introduction to the best ones.`)} />}>
        {a.segment === "residential" ? "Draft a campaign for this area" : "Find businesses in this area"}
      </Button>
    </Panel>
  );
}

function AreaTable({ areas, selected, onSelect }: { areas: Area[]; selected?: string; onSelect: (id: string) => void }) {
  return (
    <Panel title="Areas compared" note="Higher scores combine building sizes, demand and how much data there is.">
      <ul className="grid gap-x-8 gap-y-1 sm:grid-cols-2 xl:grid-cols-3">
        {areas.map((a) => (
          <li key={a.id}>
            <button type="button" aria-pressed={a.id === selected} onClick={() => onSelect(a.id)} className={cn("flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50", a.id === selected && "bg-accent font-medium")}>
              {a.name}
              <Score value={a.score} />
            </button>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function Businesses({ rows }: { rows: Business[] }) {
  const groups = Object.entries(Object.groupBy(rows, (b) => b.category || "other")).sort((a, b) => b[1]!.length - a[1]!.length);
  if (!rows.length) return null;
  return (
    <Panel title="Businesses found" note={`${plural(rows.length, "business", "businesses")} in ${plural(groups.length, "group")}`} action={<Link href="/crm?type=b2b" className="text-sm font-medium text-primary underline-offset-4 hover:underline">Open in the CRM</Link>}>
      <div className="grid gap-x-8 gap-y-6 md:grid-cols-2 xl:grid-cols-3">
        {groups.map(([g, list]) => (
          <div key={g} className="min-w-0">
            <h3 className="mb-1 font-sans text-sm font-semibold">
              {words(g)} <Tag>{list!.length}</Tag>
            </h3>
            <ul className="divide-y text-sm">
              {[...list!]
                .sort((a, b) => b.score - a.score)
                .slice(0, 6)
                .map((b) => (
                  <li key={b.id} className="flex items-center justify-between gap-3 py-1.5">
                    <span className="min-w-0 truncate">
                      <Link href={`/crm/${b.id}`} className="underline-offset-4 hover:underline">
                        {b.name}
                      </Link>
                      <span className="text-muted-foreground">, {b.locality}</span>
                    </span>
                    <Score value={b.score} />
                  </li>
                ))}
            </ul>
          </div>
        ))}
      </div>
    </Panel>
  );
}
