"use client";

import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Load, PageHead, Panel, Tag } from "@/components/bits";
import { ChartPanel, DailyBars, RankBars, SERIES } from "@/components/charts";
import { Recommendations } from "@/components/recommendations";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, useAction, useApi } from "@/lib/api";
import { channelName, inr, num } from "@/lib/format";
import type { Bucket, Daily, Experiment, Recommendation, Stats, Totals } from "@/lib/types";

import { Experiments } from "../campaigns/campaigns";

type Named = Bucket & { name: string };
type Report = { days: number; totals: Totals; daily: Daily[]; campaigns: (Stats & { name: string; channel: string; status: string })[]; channels: Named[]; areas: Named[]; segments: Named[]; attribution: string; experiments: Experiment[] };

const RANGES = [7, 14, 30, 90];

export function Analytics() {
  const { can } = useApp();
  const [days, setDays] = useState(30);
  const q = useApi<Report>(`/analytics?days=${days}`);
  const recs = useApi<Recommendation[]>("/recommendations");
  const refresh = useAction(() => api("/recommendations/refresh", { method: "POST" }), { success: "Recommendations are up to date" });
  return (
    <>
      <PageHead title="Analytics" note="What your spend produced, from first enquiry to sale.">
        <div className="flex rounded-lg border bg-card p-0.5" role="group" aria-label="Period">
          {RANGES.map((r) => (
            <Button key={r} size="sm" variant={days === r ? "secondary" : "ghost"} aria-pressed={days === r} onClick={() => setDays(r)}>
              {r} days
            </Button>
          ))}
        </div>
      </PageHead>
      <Load query={q} rows={8}>
        {(d) =>
          d.totals.leads || d.totals.spend || d.totals.emails_sent ? (
            <Content
              d={d}
              recs={recs.data ?? []}
              action={
                can("campaigns") && (
                  <Button size="sm" variant="ghost" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
                    <RefreshCw aria-hidden />
                    Check again
                  </Button>
                )
              }
            />
          ) : (
            <Panel>
              <Empty
                title="Nothing to measure in this period"
                action={
                  <Button nativeButton={false} render={<Link href="/campaigns" />}>
                    See campaigns
                  </Button>
                }
              >
                Results appear once a campaign is live and people respond.
              </Empty>
            </Panel>
          )
        }
      </Load>
    </>
  );
}

function Content({ d, recs, action }: { d: Report; recs: Recommendation[]; action: React.ReactNode }) {
  const t = d.totals;
  const figures: [string, string, string][] = [
    ["Cost per qualified lead", t.cost_per_qualified ? inr(t.cost_per_qualified) : "Not yet", "Ad spend divided by qualified leads from ads"],
    ["Cost to win a customer", t.acquisition_cost ? inr(t.acquisition_cost) : "Not yet", "Ad spend divided by sales from ads"],
    ["Return on ad spend", t.roas ? `${num(Math.round(t.roas * 10) / 10)}×` : "Not yet", "Revenue from ads for each rupee spent"],
    ["Revenue", inr(t.revenue), "Sales to customers who first came in during this period"],
  ];
  return (
    <div className="space-y-5">
      <section aria-label="Key figures" className="rounded-xl border bg-card">
        <dl className="grid sm:grid-cols-2 xl:grid-cols-4">
          {figures.map(([k, v, note]) => (
            <div key={k} className="px-5 py-5">
              <dt className="text-[0.8rem] text-muted-foreground">{k}</dt>
              <dd className="mt-1 font-heading text-[1.7rem] leading-none font-semibold tracking-[-0.02em]">{v}</dd>
              <dd className="mt-2 text-xs text-muted-foreground">{note}</dd>
            </div>
          ))}
        </dl>
        <p className="border-t px-5 py-2.5 text-xs text-muted-foreground">
          {d.attribution} {!t.enough_data && "There are too few results so far to draw firm conclusions."}
        </p>
      </section>

      <div className="grid gap-5 xl:grid-cols-2">
        <ChartPanel title="Advertising spend" note="Per day" rows={d.daily} columns={[{ key: "day", label: "Day" }, { key: "spend", label: "Spend", align: "right", format: (v) => inr(v) }]}>
          <DailyBars data={d.daily} dataKey="spend" name="spent" color={SERIES.blue} format={(v) => inr(v)} height={180} />
        </ChartPanel>
        <ChartPanel title="Qualified leads" note="Per day" rows={d.daily} columns={[{ key: "day", label: "Day" }, { key: "leads", label: "All enquiries", align: "right" }, { key: "qualified", label: "Qualified", align: "right" }]}>
          <DailyBars data={d.daily} dataKey="qualified" name="qualified" color={SERIES.orange} format={(v) => num(v)} height={180} />
        </ChartPanel>
      </div>

      <Panel title="Recommendations" note="Drawn from the figures on this page. They describe what happened, not proof of cause." action={action}>
        <Recommendations items={recs} />
      </Panel>

      <Breakdown title="Channels" rows={d.channels.map((c) => ({ ...c, name: channelName(c.name) }))} />
      <Breakdown title="Campaigns" rows={d.campaigns} href={(c) => `/campaigns/${c.id}`} />

      <div className="grid items-start gap-5 xl:grid-cols-2">
        <Panel title="Qualified leads by area" note="Pale bars rest on too few leads to compare.">
          {d.areas.length ? <RankBars rows={d.areas.map((a) => ({ name: a.name, value: a.qualified, note: `of ${a.leads}`, thin: !a.enough_data }))} format={num} /> : <Empty title="No areas recorded yet" />}
        </Panel>
        <Panel title="Qualified leads by customer type">
          {d.segments.length ? <RankBars rows={d.segments.map((a) => ({ name: a.name, value: a.qualified, note: `of ${a.leads}`, thin: !a.enough_data }))} format={num} /> : <Empty title="No leads yet" />}
        </Panel>
      </div>
      {d.experiments.length > 0 && <Experiments rows={d.experiments} />}
    </div>
  );
}

function Breakdown<T extends Named>({ title, rows, href }: { title: string; rows: T[]; href?: (r: T) => string }) {
  const none = <span className="text-muted-foreground">–</span>;
  if (!rows.length) return null;
  return (
    <Panel title={title} flush>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="pl-5">{title === "Channels" ? "Channel" : "Campaign"}</TableHead>
            <TableHead className="text-right">Spend</TableHead>
            <TableHead className="text-right">Leads</TableHead>
            <TableHead className="text-right">Qualified</TableHead>
            <TableHead className="text-right">Cost each</TableHead>
            <TableHead className="text-right">Visits</TableHead>
            <TableHead className="text-right">Sales</TableHead>
            <TableHead className="text-right">Revenue</TableHead>
            <TableHead className="pr-5 text-right">Return</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((r) => (
            <TableRow key={r.name} className="tabular-nums">
              <TableCell className="pl-5 whitespace-normal">
                <span className="flex flex-wrap items-center gap-2">
                  {href ? (
                    <Link href={href(r)} className="font-medium underline-offset-4 hover:underline">
                      {r.name}
                    </Link>
                  ) : (
                    <span className="font-medium">{r.name}</span>
                  )}
                  {!r.enough_data && r.leads > 0 && <Tag tone="wait">Little data</Tag>}
                </span>
              </TableCell>
              <TableCell className="text-right">{r.spend ? inr(r.spend) : none}</TableCell>
              <TableCell className="text-right">{num(r.leads)}</TableCell>
              <TableCell className="text-right">{num(r.qualified)}</TableCell>
              <TableCell className="text-right">{r.cost_per_qualified ? inr(r.cost_per_qualified) : none}</TableCell>
              <TableCell className="text-right">{num(r.appointments)}</TableCell>
              <TableCell className="text-right">{num(r.won)}</TableCell>
              <TableCell className="text-right">{r.revenue ? inr(r.revenue) : none}</TableCell>
              <TableCell className="pr-5 text-right">{r.roas ? `${num(Math.round(r.roas * 10) / 10)}×` : none}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Panel>
  );
}
