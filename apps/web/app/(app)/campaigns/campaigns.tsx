"use client";

import { ExternalLink, FileText, Plus } from "lucide-react";
import Link from "next/link";

import { useApp } from "@/components/app-context";
import { Empty, Load, PageHead, Panel, Simulated, Status, Tag } from "@/components/bits";
import { Budget } from "@/components/budget";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useApi } from "@/lib/api";
import { channelName, inr, num, plural } from "@/lib/format";
import type { Campaign, Experiment, LandingPage, Money } from "@/lib/types";

import { NewCampaign } from "./new-campaign";

export type CampaignList = { campaigns: Campaign[]; budget: Money; pages: LandingPage[]; experiments: Experiment[] };

export function Campaigns() {
  const { can } = useApp();
  const q = useApi<CampaignList>("/campaigns", { refetchInterval: 20_000 });
  return (
    <>
      <PageHead title="Campaigns" note="Everything running, waiting and finished. Figures cover the last 90 days.">
        {can("campaigns") && q.data && (
          <>
            <Button variant="outline" nativeButton={false} render={<Link href="/campaigns/pages/new" />}>
              <FileText aria-hidden />
              New page
            </Button>
            <NewCampaign pages={q.data.pages} />
          </>
        )}
      </PageHead>
      <Load query={q} rows={8}>
        {(d) => (
          <div className="space-y-5">
            <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
              <Panel flush={d.campaigns.length > 0}>
                {d.campaigns.length ? (
                  <CampaignTable rows={d.campaigns} />
                ) : (
                  <Empty
                    title="No campaigns yet"
                    action={
                      <Button nativeButton={false} render={<Link href="/agent" />}>
                        <Plus aria-hidden />
                        Ask the agent to draft some
                      </Button>
                    }
                  >
                    The agent drafts ads, emails, pages and referral offers from your goal. You can also write one yourself.
                  </Empty>
                )}
              </Panel>
              <Panel title="Marketing budget">
                <Budget money={d.budget} />
              </Panel>
            </div>
            {d.experiments.length > 0 && <Experiments rows={d.experiments} />}
            <Panel title="Pages" note="Ads and search visitors land here. Each has an enquiry form.">
              {d.pages.length ? (
                <ul className="divide-y">
                  {d.pages.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-3 first:pt-0 last:pb-0">
                      <div className="min-w-0">
                        <Link href={`/campaigns/pages/${p.id}`} className="font-medium underline-offset-4 hover:underline">
                          {p.title}
                        </Link>
                        <p className="text-xs text-muted-foreground tabular-nums">
                          {plural(p.views, "visit")}, {plural(p.enquiries, "enquiry", "enquiries")}
                          {p.language === "ta" && ", in Tamil"}
                        </p>
                      </div>
                      <div className="flex items-center gap-3">
                        <Status value={p.status} />
                        {p.status === "published" && (
                          <a href={p.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-sm font-medium text-primary underline-offset-4 hover:underline">
                            Open <ExternalLink className="size-3.5" aria-hidden />
                          </a>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty title="No pages yet">Ads need somewhere to send people. Write a page, or let the agent draft one with the ads.</Empty>
              )}
            </Panel>
          </div>
        )}
      </Load>
    </>
  );
}

function CampaignTable({ rows }: { rows: Campaign[] }) {
  const n = (v: number | undefined) => (v ? num(v) : <span className="text-muted-foreground">0</span>);
  return (
    <div className="overflow-hidden rounded-xl">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="pl-5">Campaign</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Spent</TableHead>
            <TableHead className="text-right">Leads</TableHead>
            <TableHead className="text-right">Qualified</TableHead>
            <TableHead className="text-right">Cost each</TableHead>
            <TableHead className="pr-5 text-right">Sales</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((c) => (
            <TableRow key={c.id}>
              <TableCell className="py-3 pl-5 whitespace-normal">
                <Link href={`/campaigns/${c.id}`} className="font-medium underline-offset-4 hover:underline">
                  {c.name}
                </Link>
                <span className="block text-xs text-muted-foreground">
                  {channelName(c.channel)}
                  {c.variant && `, version ${c.variant}`}
                </span>
                {c.last_error && <span className="block text-xs text-destructive">{c.last_error}</span>}
              </TableCell>
              <TableCell>
                <Status value={c.status} />
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {Number(c.budget_total) ? (
                  <>
                    {inr(c.stats?.spend)}
                    <span className="block text-xs text-muted-foreground">of {inr(c.budget_total)}</span>
                  </>
                ) : (
                  <span className="text-muted-foreground">Free</span>
                )}
              </TableCell>
              <TableCell className="text-right tabular-nums">{n(c.stats?.leads)}</TableCell>
              <TableCell className="text-right tabular-nums">{n(c.stats?.qualified)}</TableCell>
              <TableCell className="text-right tabular-nums">{c.stats?.cost_per_qualified ? inr(c.stats.cost_per_qualified) : <span className="text-muted-foreground">–</span>}</TableCell>
              <TableCell className="pr-5 text-right tabular-nums">{n(c.stats?.won)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {rows.some((c) => c.simulated) && (
        <p className="border-t px-5 py-2.5">
          <Simulated>Results are simulated</Simulated>
        </p>
      )}
    </div>
  );
}

export function Experiments({ rows }: { rows: Experiment[] }) {
  return (
    <Panel title="Experiments" note="Two versions run side by side. A winner is only named when there is enough data.">
      <ul className="divide-y">
        {rows.map((x) => (
          <li key={x.id} className="py-4 first:pt-0 last:pb-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-sans text-sm font-semibold">{x.name}</h3>
              <Status value={x.status} />
              {!x.verdict.ready && <Tag tone="wait">Not enough data</Tag>}
            </div>
            <p className="mt-1 text-sm text-muted-foreground">{x.hypothesis}</p>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              {x.results.map((r) => (
                <Link key={r.campaign_id} href={`/campaigns/${r.campaign_id}`} className="rounded-lg border p-3 text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50">
                  <span className="font-medium">
                    Version {r.variant}
                    {x.verdict.winner === r.variant && " (better)"}
                  </span>
                  <span className="mt-1 block text-muted-foreground tabular-nums">
                    {plural(r.clicks, "click")}, {r.qualified} qualified{r.rate !== null && ` (${(r.rate * 100).toFixed(1)}%)`}
                  </span>
                </Link>
              ))}
            </div>
            <p className="mt-3 text-sm">{x.verdict.text}</p>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
