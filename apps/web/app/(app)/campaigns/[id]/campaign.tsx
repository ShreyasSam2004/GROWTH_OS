"use client";

import { ArrowLeft, Link2, Pause, Pencil, Play, Send, Square, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { ApprovalCard } from "@/components/approvals";
import { Empty, Field, Load, Loading, Panel, Score, Simulated, Status } from "@/components/bits";
import { ChartPanel, DailyBars, SERIES } from "@/components/charts";
import { AudienceLine, ContentPreview } from "@/components/content-preview";
import { Disclosure } from "@/components/disclosure";
import { CopyButton } from "@/components/copy-button";
import { SchemaForm, type Schema } from "@/components/schema-form";
import { AdResults, Changes, grouped, PostState, Thumb } from "@/components/social";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction, useApi } from "@/lib/api";
import { ago, channelName, day, dayTime, inr, num, plural, words } from "@/lib/format";
import type { CampaignDetail, Lead } from "@/lib/types";

const EDITABLE = ["draft", "pending_approval", "failed"];

export function CampaignView({ id }: { id: string }) {
  const q = useApi<CampaignDetail>(`/campaigns/${id}`, { refetchInterval: (d) => (d?.status === "launching" ? 4000 : false) });
  return (
    <>
      <Link href="/campaigns" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground underline-offset-4 hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden />
        Campaigns
      </Link>
      <Load query={q} rows={8}>
        {(c) => <Detail c={c} />}
      </Load>
    </>
  );
}

function Detail({ c }: { c: CampaignDetail }) {
  const { can, now } = useApp();
  const [editing, setEditing] = useState(false);
  const [ending, setEnding] = useState(false);
  const run = can("campaigns");
  const editable = EDITABLE.includes(c.status);
  const submit = useAction(() => api(`/campaigns/${c.id}/submit`, { method: "POST" }), { success: "Ready for approval" });
  const status = useAction((s: string) => api(`/campaigns/${c.id}/status`, { body: { status: s } }), { success: (_, s) => ({ paused: "Paused", active: "Running again", completed: "Ended", cancelled: "Deleted" })[s], onSuccess: () => setEnding(false) });
  const current = c.approvals.find((a) => a.status === "pending" || a.status === "failed");
  const ads = Number(c.budget_total) > 0;
  const s = c.stats;
  return (
    <>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-[1.65rem] leading-tight font-semibold tracking-[-0.02em]">{c.name}</h1>
          <p className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <Status value={c.status} />
            {channelName(c.channel)}
            {c.simulated && <Simulated />}
            {c.started_at && <span>Started {day(c.started_at)}</span>}
          </p>
        </div>
        {run && (
          <div className="flex flex-wrap gap-2">
            {c.channel === "social" && (
              <Button variant="outline" nativeButton={false} render={<Link href="/social?tab=posts" />}>
                <Pencil aria-hidden />
                {editable ? "Edit posts" : "Open calendar"}
              </Button>
            )}
            {editable && !editing && c.channel !== "social" && (
              <Button variant="outline" onClick={() => setEditing(true)}>
                <Pencil aria-hidden />
                Edit
              </Button>
            )}
            {(c.status === "draft" || c.status === "failed") && !editing && (
              <Button onClick={() => submit.mutate()} disabled={submit.isPending}>
                <Send aria-hidden />
                Send for approval
              </Button>
            )}
            {c.status === "active" && (
              <Button variant="outline" onClick={() => status.mutate("paused")} disabled={status.isPending}>
                <Pause aria-hidden />
                Pause
              </Button>
            )}
            {c.status === "paused" && (
              <Button onClick={() => status.mutate("active")} disabled={status.isPending}>
                <Play aria-hidden />
                Resume
              </Button>
            )}
            {(c.status === "active" || c.status === "paused") && (
              <Button variant="ghost" onClick={() => setEnding(true)}>
                <Square aria-hidden />
                End
              </Button>
            )}
            {editable && (
              <Button variant="ghost" onClick={() => setEnding(true)}>
                <Trash2 aria-hidden />
                Delete
              </Button>
            )}
          </div>
        )}
      </header>

      <Dialog open={ending} onOpenChange={setEnding}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editable ? "Delete this draft?" : "End this campaign?"}</DialogTitle>
            <DialogDescription>
              {editable ? "Any approval request for it is withdrawn." : ads ? "It stops with the ad platform and any unspent budget is released. It cannot be started again." : "Unsent messages and follow-ups are cancelled. It cannot be started again."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Keep it</DialogClose>
            <Button variant="destructive" disabled={status.isPending} onClick={() => status.mutate(editable ? "cancelled" : "completed")}>
              {editable ? "Delete draft" : "End campaign"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <div className="space-y-5">
        {c.status === "launching" && <p className="rounded-lg bg-attention-soft px-4 py-3 text-sm text-attention">Sent to {channelName(c.channel)}. It is shown as live only after they confirm it.</p>}
        {current && !editing && <ApprovalCard a={current} />}
        {c.last_error && <p className="rounded-lg bg-destructive/5 px-4 py-3 text-sm text-destructive">{c.last_error}</p>}

        {s && !editable && (
          <section aria-label="Results" className="rounded-xl border bg-card">
            <dl className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
              {(
                [
                  ads && ["Spent", inr(s.spend), `of ${inr(c.budget_total)}`],
                  ads && ["Clicks", num(s.clicks), `from ${num(s.impressions)} views`],
                  ["Leads", num(s.leads), ""],
                  ["Qualified", num(s.qualified), s.cost_per_qualified ? `${inr(s.cost_per_qualified)} each` : ""],
                  ["Visits", num(s.appointments), ""],
                  ["Sales", num(s.won), s.revenue ? inr(s.revenue, { compact: true }) : ""],
                ].filter(Boolean) as [string, string, string][]
              ).map(([k, v, note]) => (
                <div key={k} className="px-5 py-4">
                  <dt className="text-[0.8rem] text-muted-foreground">{k}</dt>
                  <dd className="mt-1 font-heading text-2xl leading-none font-semibold">{v}</dd>
                  <dd className="mt-1.5 text-xs text-muted-foreground">{note}</dd>
                </div>
              ))}
            </dl>
            {!s.enough_data && <p className="border-t px-5 py-2.5 text-xs text-muted-foreground">Too few results to judge this campaign yet.</p>}
          </section>
        )}

        {c.daily.length > 1 && (
          <ChartPanel title="Clicks" note="Per day" rows={c.daily} columns={[{ key: "day", label: "Day" }, { key: "impressions", label: "Views", align: "right" }, { key: "clicks", label: "Clicks", align: "right" }, { key: "spend", label: "Spend", align: "right", format: (v) => inr(v) }]}>
            <DailyBars data={c.daily} dataKey="clicks" name="clicks" color={SERIES.blue} format={(v) => num(v)} />
          </ChartPanel>
        )}

        {c.ad_sets.length > 0 && (
          <Panel title="Audiences and adverts" note="Meta's figures, with leads counted from your own records.">
            <AdResults sets={c.ad_sets} />
          </Panel>
        )}
        {c.changes.length > 0 && (
          <Panel title="Changes made for you" note="Made under your standing permission.">
            <Changes rows={c.changes} empty="" />
          </Panel>
        )}
        {c.posts.length > 0 && !current && (
          <Panel title="Posts" note={plural(grouped(c.posts).length, "post")}>
            <ul className="divide-y">
              {grouped(c.posts).map((g) => (
                <li key={g.key} className="flex items-start gap-4 py-3 first:pt-0 last:pb-0">
                  <Thumb id={g.first.media_id} format={g.first.format} alt={g.first.alt_text} className="w-20 shrink-0 rounded-md" />
                  <div className="min-w-0 text-sm">
                    <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      {dayTime(g.first.scheduled_at)}, {g.posts.map((p) => words(p.platform)).join(" and ")}
                      <PostState posts={g.posts} />
                    </p>
                    <p className="mt-1 line-clamp-3 max-w-[70ch]">{g.first.caption}</p>
                  </div>
                </li>
              ))}
            </ul>
          </Panel>
        )}

        {editing ? (
          <Editor c={c} done={() => setEditing(false)} />
        ) : (
          !current &&
          c.channel !== "social" && (
            <Panel title="What goes out" note={c.rationale || undefined}>
              <div className="space-y-4">
                <AudienceLine channel={c.channel} audience={c.audience} budget={c.budget_total} daily={c.daily_budget} />
                <ContentPreview channel={c.channel} content={c.content} url={c.page?.url} messages={editable && c.channel === "email" ? c.messages.map((m) => ({ to: m.to_address, subject: m.subject, body: m.body })) : undefined} />
              </div>
            </Panel>
          )
        )}

        {c.page && (
          <Panel title="Page people land on" action={<Status value={c.page.status} />}>
            <Link href={`/campaigns/pages/${c.page.id}`} className="text-sm font-medium underline-offset-4 hover:underline">
              {c.page.title}
            </Link>
            {c.page.status !== "published" && <p className="mt-1 text-sm text-attention">Approve this page before the ads can launch.</p>}
          </Panel>
        )}

        {c.channel === "referral" && c.status === "active" && <ReferralLinks c={c} />}

        {!editable && c.messages.length > 0 && (
          <Panel title="Emails" note={plural(c.messages.length, "email")} flush>
            <div className="divide-y border-t">
              {c.messages.map((m) => (
                <Disclosure key={m.id} summary={m.subject} note={<span className="flex items-center gap-2">{m.lead} <Status value={m.status} /></span>}>
                  <p className="text-xs text-muted-foreground">
                    To {m.to_address}, {ago(m.at, now)}
                  </p>
                  {m.error && <p className="text-sm text-destructive">{m.error}</p>}
                  <p className="mt-2 max-w-[70ch] text-sm whitespace-pre-line">{m.body}</p>
                </Disclosure>
              ))}
            </div>
          </Panel>
        )}

        {!editable && (
          <Panel title="Leads from this campaign" action={c.leads.length > 0 && <Link href={`/crm?campaign_id=${c.id}`} className="text-sm font-medium text-primary underline-offset-4 hover:underline">Open in the CRM</Link>}>
            {c.leads.length ? (
              <ul className="divide-y text-sm">
                {c.leads.slice(0, 10).map((l) => (
                  <li key={l.id} className="flex items-center justify-between gap-4 py-2 first:pt-0 last:pb-0">
                    <span className="min-w-0 truncate">
                      <Link href={`/crm/${l.id}`} className="font-medium underline-offset-4 hover:underline">
                        {l.name}
                      </Link>
                      {l.locality && <span className="text-muted-foreground">, {l.locality}</span>}
                    </span>
                    <span className="flex shrink-0 items-center gap-4">
                      <span className="text-muted-foreground">{words(l.stage)}</span>
                      <Score value={l.score} />
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title="No leads yet">People who enquire through this campaign appear here.</Empty>
            )}
          </Panel>
        )}
      </div>
    </>
  );
}

function Editor({ c, done }: { c: CampaignDetail; done: () => void }) {
  const schema = useApi<Schema>(`/content-schema/${c.channel}`);
  const [name, setName] = useState(c.name);
  const [content, setContent] = useState(c.content);
  const [budget, setBudget] = useState(String(Number(c.budget_total)));
  const [days, setDays] = useState(String(c.audience.days ?? 30));
  const [messages, setMessages] = useState<Record<string, { subject: string; body: string }>>({});
  const ads = Number(c.budget_total) > 0;
  const email = c.channel === "email" && c.messages.length > 0;
  const save = useAction(() => api(`/campaigns/${c.id}`, { method: "PATCH", body: { name, content, messages, ...(ads ? { budget_total: budget, days: Number(days) } : {}) } }), { success: "Saved as a draft. Send it for approval when ready.", onSuccess: done });
  const drop = useAction((mid: string) => api(`/campaigns/${c.id}/messages/${mid}`, { method: "DELETE" }), { success: "Removed from this campaign" });
  return (
    <form
      className="grid gap-6 rounded-xl border bg-card p-5"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div>
        <h2 className="text-lg font-semibold">Edit campaign</h2>
        <p className="text-sm text-muted-foreground">Any approval already requested is withdrawn, so what goes live is always what was approved.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Name" htmlFor="ed-name">
          <Input id="ed-name" value={name} onChange={(e) => setName(e.target.value)} required minLength={3} maxLength={120} />
        </Field>
        {ads && (
          <>
            <Field label="Total budget (₹)" htmlFor="ed-budget">
              <Input id="ed-budget" type="number" min={1} value={budget} onChange={(e) => setBudget(e.target.value)} required />
            </Field>
            <Field label="Days to run" htmlFor="ed-days">
              <Input id="ed-days" type="number" min={1} max={90} value={days} onChange={(e) => setDays(e.target.value)} required />
            </Field>
          </>
        )}
      </div>
      {schema.data ? <SchemaForm schema={schema.data} value={content} onChange={setContent} only={email ? ["follow_ups"] : undefined} /> : <Loading rows={3} />}
      {email && (
        <fieldset>
          <legend className="mb-2 text-sm font-medium">Each person&apos;s email</legend>
          <div className="divide-y rounded-lg border">
            {c.messages.map((m) => {
              const v = messages[m.id] ?? { subject: m.subject, body: m.body };
              const set = (x: Partial<typeof v>) => setMessages({ ...messages, [m.id]: { ...v, ...x } });
              return (
                <Disclosure key={m.id} summary={m.lead} note={m.to_address}>
                  <div className="grid gap-2">
                    <Input aria-label={`Subject for ${m.lead}`} value={v.subject} onChange={(e) => set({ subject: e.target.value })} />
                    <Textarea aria-label={`Email to ${m.lead}`} rows={8} value={v.body} onChange={(e) => set({ body: e.target.value })} />
                    <Button type="button" size="sm" variant="ghost" className="w-fit" disabled={drop.isPending} onClick={() => drop.mutate(m.id)}>
                      <Trash2 aria-hidden />
                      Do not email them
                    </Button>
                  </div>
                </Disclosure>
              );
            })}
          </div>
        </fieldset>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending || !schema.data}>
          Save draft
        </Button>
        <Button type="button" variant="ghost" onClick={done}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function ReferralLinks({ c }: { c: CampaignDetail }) {
  const { can } = useApp();
  const [search, setSearch] = useState("");
  const won = useApi<{ leads: Lead[] }>(can("leads") ? `/leads?stage=won&size=20&search=${encodeURIComponent(search)}` : null);
  const add = useAction((lead_id: string | null) => api<{ url: string }>(`/campaigns/${c.id}/referral-links`, { body: { lead_id } }), { success: "Link ready to share" });
  const has = new Set(c.referral_links.map((r) => r.referrer));
  return (
    <Panel title="Referral links" note="Each link is personal, so you know who to thank.">
      {c.referral_links.length > 0 && (
        <ul className="mb-5 divide-y text-sm">
          {c.referral_links.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5 first:pt-0">
              <div className="min-w-0">
                <p className="font-medium">{r.referrer ?? "Anyone"}</p>
                <p className="truncate text-xs text-muted-foreground">{r.url}</p>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs text-muted-foreground tabular-nums">{plural(r.clicks, "visit")}</span>
                <CopyButton text={r.url} label="Copy link" />
              </div>
            </li>
          ))}
        </ul>
      )}
      {can("leads") && (
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Input aria-label="Find a customer" placeholder="Find a customer who bought" className="max-w-64" value={search} onChange={(e) => setSearch(e.target.value)} />
            {!c.referral_links.some((r) => !r.referrer) && (
              <Button variant="outline" onClick={() => add.mutate(null)} disabled={add.isPending}>
                <Link2 aria-hidden />
                One link for everyone
              </Button>
            )}
          </div>
          <ul className="mt-3 flex flex-wrap gap-2">
            {won.data?.leads
              .filter((l) => !has.has(l.name))
              .slice(0, 8)
              .map((l) => (
                <li key={l.id}>
                  <Button size="sm" variant="outline" disabled={add.isPending} onClick={() => add.mutate(l.id)}>
                    <Link2 aria-hidden />
                    {l.name}
                  </Button>
                </li>
              ))}
          </ul>
          {won.data?.leads.length === 0 && <p className="mt-2 text-sm text-muted-foreground">No won customers match.</p>}
        </div>
      )}
    </Panel>
  );
}
