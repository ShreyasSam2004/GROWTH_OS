"use client";

import { ArrowRight, CalendarDays, Inbox, ShieldCheck } from "lucide-react";
import Link from "next/link";

import { useApp } from "@/components/app-context";
import { Empty, Load, PageHead, Panel, Status } from "@/components/bits";
import { Budget } from "@/components/budget";
import { ChartPanel, DailyBars, SERIES } from "@/components/charts";
import { Recommendations } from "@/components/recommendations";
import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";
import { ago, dayTime, inr, num, plural, words } from "@/lib/format";
import type { Daily, Money, Recommendation, Run, Totals } from "@/lib/types";

type Overview = {
  totals: Totals; daily: Daily[]; funnel: { stage: string; count: number }[]; budget: Money; approvals: { id: string; title: string; summary: string; amount: string }[]; run: Run | null;
  recommendations: Recommendation[]; appointments: { id: string; starts_at: string; kind: string; lead_id: string; lead: string; locality: string }[];
  activity: { id: string; type: string; title: string; lead_id: string | null; lead: string | null; campaign_id: string | null; at: string }[]; waiting: number;
};

export default function OverviewPage() {
  const q = useApi<Overview>("/overview", { refetchInterval: 20_000 });
  const { org } = useApp();
  return (
    <>
      <PageHead title="Overview" note={`What marketing did for ${org.name} in the last 30 days.`}>
        <Button nativeButton={false} render={<Link href="/agent" />}>
          Give the agent a goal
        </Button>
      </PageHead>
      <Load query={q} rows={8}>
        {(d) => <Content d={d} />}
      </Load>
    </>
  );
}

function Content({ d }: { d: Overview }) {
  const { now } = useApp();
  if (!d.run && !d.totals.leads)
    return (
      <Panel>
        <Empty
          title="Start by telling the agent what you want"
          action={
            <Button nativeButton={false} render={<Link href="/agent" />}>
              Set an objective
            </Button>
          }
        >
          Describe who you want to reach and how much you can spend. It will research, find prospects and draft campaigns for you to approve. Results appear here as they arrive.
        </Empty>
      </Panel>
    );
  return (
    <div className="space-y-5">
      {(d.approvals.length > 0 || d.waiting > 0) && (
        <section aria-label="Waiting for you" className="flex flex-wrap gap-x-10 gap-y-4 rounded-xl border border-attention-line bg-attention-soft px-5 py-4">
          {d.approvals.length > 0 && (
            <Waiting icon={ShieldCheck} href="/agent" action="Review">
              {plural(d.approvals.length, "item")} {d.approvals.length === 1 ? "needs" : "need"} your approval
            </Waiting>
          )}
          {d.waiting > 0 && (
            <Waiting icon={Inbox} href="/conversations" action="Reply">
              {plural(d.waiting, "customer")} {d.waiting === 1 ? "is" : "are"} waiting for a person
            </Waiting>
          )}
        </section>
      )}
      <Chain t={d.totals} />
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="space-y-5">
          <div className="grid gap-5 xl:grid-cols-2">
            <ChartPanel title="Advertising spend" note="Per day" rows={d.daily} columns={[{ key: "day", label: "Day" }, { key: "spend", label: "Spend", align: "right", format: (v) => inr(v) }]}>
              <DailyBars data={d.daily} dataKey="spend" name="spent" color={SERIES.blue} format={(v) => inr(v)} />
            </ChartPanel>
            <ChartPanel title="Qualified leads" note="Per day" rows={d.daily} columns={[{ key: "day", label: "Day" }, { key: "leads", label: "All enquiries", align: "right" }, { key: "qualified", label: "Qualified", align: "right" }]}>
              <DailyBars data={d.daily} dataKey="qualified" name="qualified" color={SERIES.orange} format={(v) => num(v)} />
            </ChartPanel>
          </div>
          <Panel title="Recommendations" note="Based on your own results. Nothing changes until you accept.">
            <Recommendations items={d.recommendations} />
          </Panel>
          <Pipeline funnel={d.funnel} />
        </div>
        <div className="space-y-5">
          <Panel title="Marketing budget">
            <Budget money={d.budget} />
          </Panel>
          {d.run && (
            <Panel title="Latest agent run" action={<Status value={d.run.status} />}>
              <p className="line-clamp-3 text-sm">{d.run.summary || d.run.objective}</p>
              <Link href={`/agent?run=${d.run.id}`} className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-primary underline-offset-4 hover:underline">
                See what it did <ArrowRight className="size-3.5" aria-hidden />
              </Link>
            </Panel>
          )}
          <Panel title="Coming up">
            {d.appointments.length ? (
              <ul className="space-y-3">
                {d.appointments.map((a) => (
                  <li key={a.id} className="flex gap-3 text-sm">
                    <CalendarDays className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <div>
                      <Link href={`/crm/${a.lead_id}`} className="font-medium underline-offset-4 hover:underline">
                        {a.lead}
                      </Link>
                      <p className="text-muted-foreground">
                        {a.kind}
                        {a.locality && ` in ${a.locality}`}, {dayTime(a.starts_at)}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">No visits booked yet.</p>
            )}
          </Panel>
          <Panel title="Recent activity">
            <ul className="space-y-2.5 text-sm">
              {d.activity.map((a) => (
                <li key={a.id} className="flex justify-between gap-3">
                  <span className="min-w-0">
                    {a.lead_id && a.lead && (
                      <Link href={`/crm/${a.lead_id}`} className="block font-medium underline-offset-4 hover:underline">
                        {a.lead}
                      </Link>
                    )}
                    <span className={a.lead ? "text-muted-foreground" : ""}>{a.title}</span>
                  </span>
                  <span className="shrink-0 text-xs leading-5 text-muted-foreground">{ago(a.at, now)}</span>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
      </div>
    </div>
  );
}

function Waiting({ icon: Icon, href, action, children }: { icon: typeof Inbox; href: string; action: string; children: React.ReactNode }) {
  return (
    <p className="flex items-center gap-3 text-sm font-medium text-attention">
      <Icon className="size-4" aria-hidden />
      <span>{children}</span>
      <Link href={href} className="underline underline-offset-4">
        {action}
      </Link>
    </p>
  );
}

/** Money in, sales out: the one line an owner reads first. */
function Chain({ t }: { t: Totals }) {
  const links = [
    { label: "Spent on ads", value: inr(t.spend), note: "" },
    { label: "Enquiries", value: num(t.inbound), note: t.email_replies ? `plus ${plural(t.email_replies, "email reply", "email replies")}` : "" },
    { label: "Qualified", value: num(t.qualified), note: t.cost_per_qualified ? `${inr(t.cost_per_qualified)} each from ads` : "" },
    { label: "Visits booked", value: num(t.appointments), note: "" },
    { label: "Sales won", value: num(t.won), note: t.acquisition_cost ? `${inr(t.acquisition_cost)} each from ads` : "" },
    { label: "Revenue", value: inr(t.revenue, { compact: true }), note: t.ad_revenue ? `${inr(t.ad_revenue, { compact: true })} from ads` : "" },
  ];
  return (
    <section aria-label="Results in the last 30 days" className="rounded-xl border bg-card">
      <ol className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6">
        {links.map((l, i) => (
          <li key={l.label} className="relative border-border px-5 py-4 max-xl:border-b xl:not-first:border-l">
            <p className="text-[0.8rem] text-muted-foreground">{l.label}</p>
            <p className="mt-1 font-heading text-[1.7rem] leading-none font-semibold tracking-[-0.02em]">{l.value}</p>
            <p className="mt-1.5 min-h-4 text-xs text-muted-foreground">{l.note}</p>
            {i > 0 && (
              <span aria-hidden className="absolute top-1/2 -left-2.5 hidden size-5 -translate-y-1/2 place-items-center rounded-full border bg-card text-muted-foreground xl:grid">
                <ArrowRight className="size-3" />
              </span>
            )}
          </li>
        ))}
      </ol>
      {!t.enough_data && t.leads > 0 && <p className="border-t px-5 py-2.5 text-xs text-muted-foreground">There is not much data yet, so treat costs as a first indication.</p>}
    </section>
  );
}

function Pipeline({ funnel }: { funnel: { stage: string; count: number }[] }) {
  const max = Math.max(1, ...funnel.map((f) => f.count));
  return (
    <Panel title="How far customers got" note="Customers added in the last 30 days who reached each stage. Lost deals are left out." action={<Link href="/crm" className="text-sm font-medium text-primary underline-offset-4 hover:underline">Open the CRM</Link>}>
      <ol className="space-y-2.5 text-sm">
        {funnel.map((f) => (
          <li key={f.stage} className="grid grid-cols-[6.5rem_minmax(0,1fr)_2rem] items-center gap-3">
            <span className="text-muted-foreground">{words(f.stage)}</span>
            <span className="h-3" aria-hidden>
              <span className="block h-full rounded-r-[4px]" style={{ width: `${(f.count / max) * 100}%`, background: SERIES.blue }} />
            </span>
            <span className="text-right font-semibold tabular-nums">{num(f.count)}</span>
          </li>
        ))}
      </ol>
    </Panel>
  );
}
