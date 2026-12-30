"use client";

import Link from "next/link";
import { useState } from "react";

import { Empty, Load, Panel, Status } from "@/components/bits";
import { ChartPanel, DailyBars, SERIES } from "@/components/charts";
import { AdResults, Changes, Thumb } from "@/components/social";
import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";
import { day, inr, num, plural, words } from "@/lib/format";
import type { SocialResults } from "@/lib/types";

const RANGES = [7, 30, 90];

export function Results() {
  const [days, setDays] = useState(30);
  const q = useApi<SocialResults>(`/social/results?days=${days}`, { refetchInterval: 60_000 });
  return (
    <>
      <div className="mb-5 flex w-fit rounded-lg border bg-card p-0.5" role="group" aria-label="Period">
        {RANGES.map((r) => (
          <Button key={r} size="sm" variant={days === r ? "secondary" : "ghost"} aria-pressed={days === r} onClick={() => setDays(r)}>
            {r} days
          </Button>
        ))}
      </div>
      <Load query={q} rows={8}>
        {(d) => <Content d={d} />}
      </Load>
    </>
  );
}

function Content({ d }: { d: SocialResults }) {
  const { totals: t, paid, organic } = d;
  if (!t.reach && !t.leads && !d.campaigns.length)
    return (
      <Panel>
        <Empty title="Nothing to measure yet">Results appear after the first post is published or the first advert goes live.</Empty>
      </Panel>
    );
  const figures: [string, string, string][] = [
    ["Reach", num(t.reach), `${num(organic.reach)} from posts, ${num(paid.reach)} from adverts`],
    ["Engagement", num(t.engagements), t.reach ? `${((t.engagements / t.reach) * 100).toFixed(1)}% of the people reached` : ""],
    ["Leads", num(t.leads), t.cost_per_lead ? `${inr(t.cost_per_lead)} for each lead from adverts` : `${num(t.qualified)} qualified`],
    ["Sales", num(t.conversions), t.revenue ? inr(t.revenue) : "None in this period yet"],
    ["Cost to win a customer", t.acquisition_cost ? inr(t.acquisition_cost) : "Not yet", `${inr(paid.spend)} spent on adverts`],
    ["Return on investment", t.roi !== null && paid.conversions ? `${num(Math.round(t.roi * 100))}%` : "Not yet", paid.conversions ? "Profit over advert spend, from advert sales only" : "Needs at least one sale from an advert"],
  ];
  const reach = d.daily.map((x) => ({ ...x, reach: x.organic_reach + x.paid_reach }));
  return (
    <div className="space-y-5">
      <section aria-label="Key figures" className="rounded-xl border bg-card">
        <dl className="grid grid-cols-2 xl:grid-cols-3">
          {figures.map(([k, v, note]) => (
            <div key={k} className="px-4 py-4 sm:px-5 sm:py-5">
              <dt className="text-[0.8rem] text-muted-foreground">{k}</dt>
              <dd className="mt-1 font-heading text-[1.4rem] leading-none sm:text-[1.7rem] font-semibold tracking-[-0.02em]">{v}</dd>
              <dd className="mt-2 text-xs text-muted-foreground">{note}</dd>
            </div>
          ))}
        </dl>
        <p className="border-t px-5 py-2.5 text-xs text-muted-foreground">Reach adds up each post and each day, so someone who saw two posts counts twice. Leads and sales come from your own CRM.</p>
      </section>

      <div className="grid gap-5 xl:grid-cols-2">
        <ChartPanel
          title="Reach"
          note="Per day. Posts count on the day they went out."
          rows={reach}
          columns={[{ key: "day", label: "Day", format: (v) => day(v) }, { key: "organic_reach", label: "Posts", align: "right", format: (v) => num(v) }, { key: "paid_reach", label: "Adverts", align: "right", format: (v) => num(v) }, { key: "engagements", label: "Engagement", align: "right", format: (v) => num(v) }]}
        >
          <DailyBars data={reach} dataKey="reach" name="reached" color={SERIES.blue} format={num} height={180} />
        </ChartPanel>
        <ChartPanel title="Leads" note="From posts and adverts, per day" rows={d.daily} columns={[{ key: "day", label: "Day", format: (v) => day(v) }, { key: "leads", label: "Leads", align: "right" }, { key: "spend", label: "Advert spend", align: "right", format: (v) => inr(v) }]}>
          <DailyBars data={d.daily} dataKey="leads" name="leads" color={SERIES.orange} format={num} height={180} />
        </ChartPanel>
      </div>

      {d.campaigns.map((c) => (
        <Panel
          key={c.id}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Link href={`/campaigns/${c.id}`} className="underline-offset-4 hover:underline">
                {c.name}
              </Link>
              <Status value={c.status} />
            </span>
          }
          note={`${inr(c.period_spend)} spent in this period, from an approved total of ${inr(c.budget)}`}
        >
          {c.last_error && <p className="mb-3 text-sm text-destructive">{c.last_error}</p>}
          <AdResults sets={c.audiences} />
        </Panel>
      ))}

      <div className="grid items-start gap-5 xl:grid-cols-2">
        <Panel title="Changes made for you" note="Each one follows your standing permission and is kept here with its reasons.">
          <Changes rows={d.changes} empty="No adverts have needed changing in this period." />
        </Panel>
        <Panel title="Posts people responded to most" note={`${plural(organic.posts, "post")} published in this period`}>
          {d.best_posts.length ? (
            <ul className="divide-y">
              {d.best_posts.map((p) => (
                <li key={p.id} className="flex gap-3 py-3 first:pt-0 last:pb-0">
                  <Thumb id={p.media_id} format={p.format} alt={p.caption} className="w-14 shrink-0 rounded-md" />
                  <div className="min-w-0 text-sm">
                    <p className="line-clamp-2">{p.caption}</p>
                    <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                      {words(p.platform)}, {day(p.published_at)}. {num(p.metrics.reach)} reached, {num(p.metrics.engagements)} engaged
                      {p.permalink && (
                        <>
                          {" "}
                          <a href={p.permalink} target="_blank" rel="noreferrer" className="font-medium text-primary underline-offset-4 hover:underline">
                            Open
                          </a>
                        </>
                      )}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">Figures arrive a few hours after a post is published.</p>
          )}
        </Panel>
      </div>
    </div>
  );
}
