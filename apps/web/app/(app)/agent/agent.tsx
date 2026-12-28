"use client";

import { AlertTriangle, Check, Circle, CircleDot, Loader2, OctagonX, Pause, Send } from "lucide-react";
import { cn } from "cn";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { ApprovalCard } from "@/components/approvals";
import { Empty, Failed, Load, Loading, NativeSelect, PageHead, Panel, Score, Simulated, Status } from "@/components/bits";
import { Budget } from "@/components/budget";
import { Recommendations } from "@/components/recommendations";
import { Schedules } from "@/components/schedules";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction, useApi } from "@/lib/api";
import { ago, channelName, clock, day, inr, num, plural, words } from "@/lib/format";
import type { Approval, Run, RunDetail, Settings } from "@/lib/types";
import { steps, useRun, type Step } from "@/lib/use-run";

type RunRow = Pick<Run, "id" | "objective" | "status" | "created_at">;

export function Agent() {
  const params = useSearchParams();
  const router = useRouter();
  const { can } = useApp();
  const runs = useApi<RunRow[]>("/runs");
  const asked = params.get("objective");
  const chosen = params.get("run") ?? runs.data?.[0]?.id ?? null;
  const [writing, setWriting] = useState(false);
  const busy = runs.data?.some((r) => r.status === "queued" || r.status === "running");
  const compose = writing || !!asked || runs.data?.length === 0;

  return (
    <>
      <PageHead title="AI Growth Agent" note="Give it a goal. It researches, plans and drafts. You approve anything that is published, sent or paid for.">
        {!compose && can("agent") && (
          <Button onClick={() => setWriting(true)} disabled={busy}>
            {busy ? "Working on your last goal" : "New goal"}
          </Button>
        )}
      </PageHead>
      {compose && (
        <Composer
          key={asked ?? ""}
          initial={asked ?? ""}
          cancel={runs.data?.length ? () => (setWriting(false), router.replace("/agent")) : undefined}
          started={(id) => (setWriting(false), router.replace(`/agent?run=${id}`))}
        />
      )}
      {runs.isPending && <Loading rows={8} />}
      {runs.error && <Failed error={runs.error} retry={() => void runs.refetch()} />}
      {chosen && <RunView key={chosen} id={chosen} runs={runs.data ?? []} pick={(id) => router.replace(`/agent?run=${id}`)} />}
    </>
  );
}

function Composer({ initial, cancel, started }: { initial: string; cancel?: () => void; started: (id: string) => void }) {
  const { settings, demo, can } = useApp();
  const area = "in your area";
  const [text, setText] = useState(initial);
  const start = useAction((objective: string) => api<{ id: string }>("/runs", { body: { objective } }), { onSuccess: (r) => started(r.id) });
  const ideas = [
    `Find new customers ${area}. My monthly marketing budget is ${inr(settings.monthly_budget)}. Prioritise qualified enquiries and booked ${settings.org.industry === "solar" ? "site visits" : "appointments"}.`,
    "Find 25 businesses that match our ideal customers and draft a personal introduction to each.",
    "Review the last 30 days and tell me where to put next month's budget.",
  ];
  if (!can("agent")) return <Panel className="mb-5">Only owners, admins and marketers can give the agent a goal.</Panel>;
  return (
    <form
      className="mb-6 rounded-xl border bg-card p-5"
      onSubmit={(e) => {
        e.preventDefault();
        start.mutate(text.trim());
      }}
    >
      <label htmlFor="objective" className="font-heading text-lg font-semibold">
        What do you want to achieve?
      </label>
      <Textarea id="objective" value={text} onChange={(e) => setText(e.target.value)} minLength={10} maxLength={2000} required rows={3} className="mt-3 text-base md:text-base" placeholder="Who should we reach, where, and what counts as success?" />
      <div className="mt-3 flex flex-wrap gap-2">
        {ideas.map((i) => (
          <button key={i} type="button" onClick={() => setText(i)} className="max-w-full truncate rounded-md border px-2.5 py-1 text-left text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50">
            {i}
          </button>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button type="submit" size="lg" disabled={start.isPending || text.trim().length < 10 || settings.org.automation_paused}>
          <Send aria-hidden />
          {start.isPending ? "Starting…" : "Start"}
        </Button>
        {cancel && (
          <Button type="button" size="lg" variant="ghost" onClick={cancel}>
            Cancel
          </Button>
        )}
        <p className="text-xs text-muted-foreground">
          {settings.org.automation_paused ? "Automation is paused. Resume it to start." : `Uses at most ${inr(settings.run_cost_limit)} of data and AI costs${demo ? ", all simulated here" : ""}. Advertising is only ever spent after you approve it.`}
        </p>
      </div>
    </form>
  );
}

function RunView({ id, runs, pick }: { id: string; runs: RunRow[]; pick: (id: string) => void }) {
  const { query, events, active, connected } = useRun(id);
  const pending = useApi<Approval[]>("/approvals?status=pending", { refetchInterval: 10_000 });
  const settings = useApi<Settings>("/settings");
  return (
    <Load query={query} rows={8}>
      {(run) => {
        const waiting = run.approvals.filter((a) => a.status === "pending");
        const decided = run.approvals.filter((a) => a.status !== "pending");
        const elsewhere = (pending.data ?? []).filter((a) => a.run_id !== id);
        const s = settings.data;
        return (
          <div className="space-y-6">
            <Objective run={run} runs={runs} pick={pick} active={active} />
            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_21rem]">
              <div className="min-w-0 space-y-6">
                {(waiting.length > 0 || elsewhere.length > 0) && (
                  <section aria-labelledby="waiting">
                    <h2 id="waiting" className="mb-3 text-[1.05rem] font-semibold">
                      Waiting for your decision
                    </h2>
                    <div className="space-y-3">
                      {waiting.map((a, i) => (
                        <ApprovalCard key={a.id} a={a} open={i === 0} />
                      ))}
                      {elsewhere.map((a) => (
                        <ApprovalCard key={a.id} a={a} />
                      ))}
                    </div>
                  </section>
                )}
                <Panel title={active ? "What it is doing" : "What it did"} action={active && !connected ? <span className="text-xs text-attention">Reconnecting…</span> : undefined}>
                  <Timeline items={steps(events)} active={active} />
                </Panel>
                {run.opportunities.length > 0 && <Opportunities run={run} />}
                {decided.length > 0 && (
                  <section aria-labelledby="decided">
                    <h2 id="decided" className="mb-3 text-[1.05rem] font-semibold">
                      Decided
                    </h2>
                    <div className="space-y-3">
                      {decided.map((a) => (
                        <ApprovalCard key={a.id} a={a} />
                      ))}
                    </div>
                  </section>
                )}
              </div>
              <div className="space-y-5">
                <Panel title="Plan">
                  <Plan run={run} />
                </Panel>
                {run.strategy.summary && <Strategy run={run} />}
                {s && (
                  <Panel title="Marketing budget">
                    <Budget money={{ limit: s.monthly_budget, committed: s.budget_committed, spent: s.budget_spent, api_limit: s.monthly_api_limit, api_spent: s.api_spent }} />
                  </Panel>
                )}
                {run.recommendations.length > 0 && (
                  <Panel title="Recommendations from this run">
                    <Recommendations items={run.recommendations} />
                  </Panel>
                )}
                <Panel title="Repeat on a schedule">
                  <Schedules objective={run.objective} />
                </Panel>
              </div>
            </div>
          </div>
        );
      }}
    </Load>
  );
}

const OUTCOME: [string, (n: number) => string][] = [
  ["prospects", (n) => `${plural(n, "business", "businesses")} found`],
  ["strong", (n) => `${num(n)} strong ${n === 1 ? "match" : "matches"}`],
  ["contactable", (n) => `${num(n)} can be emailed`],
  ["campaigns", (n) => `${plural(n, "campaign")} drafted`],
  ["budget_planned", (n) => `${inr(n)} planned`],
];

function Objective({ run, runs, pick, active }: { run: RunDetail; runs: RunRow[]; pick: (id: string) => void; active: boolean }) {
  const { can, now } = useApp();
  const cancel = useAction(() => api(`/runs/${run.id}/cancel`, { method: "POST" }), { success: "Stopping after the current step" });
  return (
    <section className="rounded-xl border bg-card p-5" aria-label="Current goal">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <Status value={run.status} />
          <span>Started {ago(run.started_at ?? run.created_at, now)}</span>
          {run.provider === "simulated" && <Simulated>Scripted AI, sample data</Simulated>}
        </div>
        <div className="flex items-center gap-2">
          {runs.length > 1 && (
            <NativeSelect aria-label="Choose a goal" value={run.id} onChange={(e) => pick(e.target.value)} className="h-8 max-w-60 text-xs">
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {day(r.created_at)}: {r.objective.slice(0, 60)}
                </option>
              ))}
            </NativeSelect>
          )}
          {active && can("agent") && (
            <Button size="sm" variant="outline" disabled={cancel.isPending || run.cancel_requested} onClick={() => cancel.mutate()}>
              <OctagonX aria-hidden />
              {run.cancel_requested ? "Stopping…" : "Stop"}
            </Button>
          )}
        </div>
      </div>
      <p className="mt-3 max-w-[75ch] font-heading text-xl leading-snug font-medium tracking-[-0.01em]">{run.objective}</p>
      {(run.summary || run.error) && <p className={cn("mt-3 max-w-[75ch] text-sm", run.status === "failed" ? "text-destructive" : "text-muted-foreground")}>{run.error || run.summary}</p>}
      {Object.keys(run.outcome).length > 0 && (
        <ul className="mt-4 flex flex-wrap gap-x-6 gap-y-1.5 border-t pt-4 text-sm font-medium tabular-nums">
          {OUTCOME.filter(([k]) => run.outcome[k]).map(([k, f]) => (
            <li key={k}>{f(run.outcome[k])}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Plan({ run }: { run: RunDetail }) {
  if (!run.plan.length) return <p className="text-sm text-muted-foreground">The plan appears as soon as the agent has reviewed your business.</p>;
  return (
    <ol className="space-y-2.5 text-sm">
      {run.plan.map((p) => {
        const done = p.status === "done";
        const doing = p.status === "doing";
        const Icon = done ? Check : doing ? CircleDot : Circle;
        return (
          <li key={p.title} className={cn("flex gap-2.5", !done && !doing && "text-muted-foreground")}>
            <Icon className={cn("mt-0.5 size-4 shrink-0", done || doing ? "text-primary" : "text-input")} aria-hidden />
            <span>
              {p.title}
              <span className="sr-only">{done ? " (done)" : doing ? " (in progress)" : " (not started)"}</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function Strategy({ run }: { run: RunDetail }) {
  const s = run.strategy;
  return (
    <Panel title="Strategy">
      <p className="text-sm">{s.summary}</p>
      <ul className="mt-4 space-y-3 border-t pt-4 text-sm">
        {s.channels?.map((c) => (
          <li key={`${c.channel}${c.segment}`}>
            <div className="flex justify-between gap-3">
              <span className="font-medium">{channelName(c.channel)}</span>
              <span className="tabular-nums">{c.budget ? inr(c.budget) : "No ad spend"}</span>
            </div>
            <p className="mt-0.5 text-xs text-muted-foreground">{c.why}</p>
          </li>
        ))}
      </ul>
      {!!s.success_measures?.length && <p className="mt-4 border-t pt-4 text-xs text-muted-foreground">Success is judged on {s.success_measures.map((x) => x.toLowerCase()).join(", ")}.</p>}
      {!!s.risks?.length && <p className="mt-2 text-xs text-muted-foreground">Keep in mind: {s.risks.join(". ")}.</p>}
    </Panel>
  );
}

function Timeline({ items, active }: { items: Step[]; active: boolean }) {
  if (!items.length) return <Empty title="Getting started">The first step will appear here in a moment.</Empty>;
  return (
    <ol className="relative" aria-live={active ? "polite" : undefined}>
      {items.map((s, i) => (
        <li key={s.seq} className="relative flex gap-3.5 pb-4 last:pb-0">
          {i < items.length - 1 && <span aria-hidden className="absolute top-5 bottom-0 left-[0.6rem] w-px bg-border" />}
          <Marker s={s} active={active} />
          <div className="min-w-0 flex-1 pt-px text-sm">
            <div className="flex justify-between gap-3">
              <p className={cn(s.kind === "say" ? "text-muted-foreground" : "font-medium")}>{s.title}</p>
              <time className="shrink-0 text-xs text-muted-foreground tabular-nums" dateTime={s.at}>
                {clock(s.at)}
              </time>
            </div>
            {s.notes.map((n) => (
              <p key={n.seq} className="mt-0.5 text-muted-foreground">
                {n.title}
                {n.detail && <span className="block text-xs">{n.detail}</span>}
              </p>
            ))}
          </div>
        </li>
      ))}
    </ol>
  );
}

function Marker({ s, active }: { s: Step; active: boolean }) {
  const base = "relative z-10 mt-0.5 grid size-5 shrink-0 place-items-center rounded-full bg-card";
  if (s.kind === "say")
    return (
      <span className={base} aria-hidden>
        <span className="size-1.5 rounded-full bg-input" />
      </span>
    );
  if (s.state === "running" && active)
    return (
      <span className={base}>
        <Loader2 className="size-4 animate-spin text-primary" aria-label="In progress" />
      </span>
    );
  if (s.state === "error" || s.tone === "bad")
    return (
      <span className={base}>
        <AlertTriangle className="size-4 text-destructive" aria-label="Problem" />
      </span>
    );
  if (s.tone === "wait")
    return (
      <span className={base}>
        <Pause className="size-4 text-attention" aria-hidden />
      </span>
    );
  return (
    <span className={cn(base, "bg-accent text-accent-foreground")} aria-hidden>
      <Check className="size-3" />
    </span>
  );
}

function Opportunities({ run }: { run: RunDetail }) {
  return (
    <Panel
      title="Best prospects from this run"
      note="A score predicts fit. It does not mean they have asked to hear from you."
      action={
        <Link href={`/crm?run_id=${run.id}`} className="text-sm font-medium text-primary underline-offset-4 hover:underline">
          See all
        </Link>
      }
    >
      <ul className="divide-y">
        {run.opportunities.map((o) => (
          <li key={o.id} className="flex flex-wrap items-start justify-between gap-x-6 gap-y-1 py-3 first:pt-0 last:pb-0">
            <div className="min-w-0 flex-1 basis-64">
              <Link href={`/crm/${o.id}`} className="text-sm font-semibold underline-offset-4 hover:underline">
                {o.name}
              </Link>
              <span className="ml-2 text-xs text-muted-foreground">
                {words(o.category)}
                {o.locality && `, ${o.locality}`}
              </span>
              <p className="mt-0.5 text-sm text-muted-foreground">{o.explanation}</p>
            </div>
            <Score value={o.score} confidence={o.confidence} className="text-sm" />
          </li>
        ))}
      </ul>
    </Panel>
  );
}
