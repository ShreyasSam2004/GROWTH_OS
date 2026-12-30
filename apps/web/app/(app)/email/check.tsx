"use client";

import { Check as Tick, ChevronLeft, ChevronRight, Pencil, Send, X } from "lucide-react";
import { useId, useState } from "react";

import { useApp } from "@/components/app-context";
import { NativeSelect, Panel, Simulated } from "@/components/bits";
import { CampaignEditor } from "@/components/campaign-editor";
import { Disclosure } from "@/components/disclosure";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { api, useAction, useApi } from "@/lib/api";
import { dayTime, num, plural } from "@/lib/format";
import type { Approval, CampaignDetail, EmailDraft } from "@/lib/types";

import { every } from "./repeats";

/** Everything the owner needs to decide on one set of emails: who, when, what it says, then yes or no. */
export function Check({ w, again }: { w: EmailDraft; again: (request: string) => void }) {
  const { can, settings } = useApp();
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [days, setDays] = useState(w.every_days);
  const [auto, setAuto] = useState(false);
  const [most, setMost] = useState(String(Math.min(100, Math.max(20, w.messages.length))));
  const campaign = useApi<CampaignDetail>(editing ? `/campaigns/${w.id}` : null);
  const n = w.messages.length;
  const steps = w.content.follow_ups ?? [];
  const later = w.send_at !== null;
  const repeat = w.can_repeat && can("approve") && days > 0;

  const approve = useAction(
    async () => {
      const r = await api<Approval>(`/approvals/${w.approval!.id}/decision`, { body: { approve: true } });
      if (repeat && r.status !== "failed") await api("/email/repeats", { body: { request: w.request, every_days: days, auto, max_emails: Number(most), campaign_id: w.id } });
      return r;
    },
    { success: (r) => (r.status === "failed" ? undefined : later ? `Approved. They go out ${dayTime(w.send_at!)}.` : "Approved. Sending now.") },
  );
  const submit = useAction(() => api(`/campaigns/${w.id}/submit`, { method: "POST" }));
  const test = useAction(() => api<{ to: string; sent: boolean }>(`/email/campaigns/${w.id}/test`, { method: "POST" }), {
    success: (r) => (r.sent ? `Test sent to ${r.to}` : "Test simulated. A live workspace sends it to your own address."),
    only: [],
  });
  const discard = useAction<boolean>(() => api(`/campaigns/${w.id}/status`, { body: { status: "cancelled" } }), {
    success: "Discarded. Nothing was sent.",
    onSuccess: (_, change) => {
      if (!change) return;
      again(w.request);
      document.getElementById("ask-email")?.focus();
    },
  });
  const busy = approve.isPending || submit.isPending || discard.isPending;

  if (editing && campaign.data) return <CampaignEditor c={campaign.data} done={() => setEditing(false)} saved={() => submit.mutate()} />;
  return (
    <section aria-labelledby={`${id}-title`} className="rounded-xl border border-attention-line bg-card p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id={`${id}-title`} className="text-lg font-semibold">
          {plural(n, "email")} ready to check
        </h2>
        {w.simulated && <Simulated>Simulated in demo</Simulated>}
      </div>
      <p className="mt-1 max-w-[75ch] text-sm text-muted-foreground">{w.request || w.name}</p>
      {w.last_error && <p className="mt-3 rounded-lg bg-destructive/5 px-4 py-3 text-sm text-destructive">{w.last_error}</p>}

      <div className="mt-5 grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)]">
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-3 text-sm">
          <dt className="text-muted-foreground">Who</dt>
          <dd>
            <span className="font-medium">{w.who || "The businesses listed"}</span>
            <span className="block text-muted-foreground">{plural(n, "person", "people")}, one email each</span>
          </dd>
          <dt className="text-muted-foreground">When</dt>
          <dd className="font-medium">{later ? dayTime(w.send_at!) : "As soon as it is approved"}</dd>
          <dt className="text-muted-foreground">After that</dt>
          <dd>{steps.length ? `${plural(steps.length, "follow-up")}, ${steps.map((f) => num(f.after_days)).join(" and ")} days later, only to people who have not replied` : "No follow-ups"}</dd>
          {w.left_out.length > 0 && (
            <>
              <dt className="text-muted-foreground">Left out</dt>
              <dd>
                <ul className="space-y-0.5">
                  {w.left_out.map((x) => (
                    <li key={x.reason}>
                      {x.reason}: <span className="tabular-nums">{num(x.count)}</span>
                    </li>
                  ))}
                </ul>
              </dd>
            </>
          )}
          {w.can_repeat && can("approve") && (
            <>
              <dt className="pt-1.5 text-muted-foreground">
                <label htmlFor={`${id}-repeat`}>Repeat</label>
              </dt>
              <dd className="space-y-3">
                <NativeSelect id={`${id}-repeat`} className="max-w-48" value={days} onChange={(e) => setDays(Number(e.target.value))}>
                  <option value={0}>Just this once</option>
                  {[...new Set([7, 14, 30, ...(w.every_days ? [w.every_days] : [])])]
                    .sort((a, b) => a - b)
                    .map((x) => (
                      <option key={x} value={x}>
                        {every(x)}
                      </option>
                    ))}
                </NativeSelect>
                {repeat && (
                  <>
                    <p className="text-muted-foreground">The agent looks again each time for people who match. Nobody gets this email twice.</p>
                    <label className="flex items-start gap-2.5">
                      <Checkbox className="mt-0.5" checked={auto} onCheckedChange={(v) => setAuto(v === true)} />
                      <span>
                        Send the later ones without asking me
                        <span className="block text-xs text-muted-foreground">You can pause this at any time.</span>
                      </span>
                    </label>
                    {auto && (
                      <label className="flex items-center gap-2">
                        At most
                        <Input type="number" required min={1} max={100} className="w-20" value={most} onChange={(e) => setMost(e.target.value)} />
                        emails each time
                      </label>
                    )}
                  </>
                )}
              </dd>
            </>
          )}
        </dl>
        <Emails w={w} />
      </div>

      {settings.org.automation_paused && <p className="mt-5 text-sm text-attention">Automation is paused, so these will not go out until you resume it.</p>}
      {w.approval && !can("approve") && <p className="mt-5 text-sm text-muted-foreground">An owner or admin has been asked to approve this.</p>}
      {can("campaigns") && (
        <div className="mt-5 flex flex-wrap gap-2 border-t pt-5">
          {w.approval ? (
            can("approve") && (
              <Button size="lg" disabled={busy || (repeat && auto && !(Number(most) >= 1 && Number(most) <= 100))} onClick={() => approve.mutate()}>
                <Tick aria-hidden />
                {approve.isPending ? "Approving…" : later ? "Approve and schedule" : `Approve and send ${num(n)}`}
              </Button>
            )
          ) : (
            <Button size="lg" disabled={busy} onClick={() => submit.mutate()}>
              <Send aria-hidden />
              Send for approval
            </Button>
          )}
          <Button size="lg" variant="outline" disabled={busy || (editing && !campaign.data)} onClick={() => setEditing(true)}>
            <Pencil aria-hidden />
            Edit
          </Button>
          <Button size="lg" variant="outline" disabled={busy || test.isPending} onClick={() => test.mutate()}>
            Send me a test
          </Button>
          {w.request && w.can_repeat && (
            <Button size="lg" variant="ghost" disabled={busy} onClick={() => discard.mutate(true)}>
              Change my request
            </Button>
          )}
          <Button size="lg" variant="ghost" disabled={busy} onClick={() => discard.mutate(false)}>
            <X aria-hidden />
            Discard
          </Button>
        </div>
      )}
    </section>
  );
}

/** The real emails, one at a time, as each person will read them. */
function Emails({ w }: { w: EmailDraft }) {
  const [at, setAt] = useState(0);
  const i = Math.min(at, w.messages.length - 1);
  const m = w.messages[i];
  const steps = w.content.follow_ups ?? [];
  return (
    <Panel flush className="bg-background">
      <div className="flex items-center justify-between gap-3 border-b py-2 pr-2 pl-4 text-sm">
        <p className="min-w-0">
          <span className="block truncate font-medium">To {m.lead}</span>
          <span className="block truncate text-xs text-muted-foreground">{m.to_address}</span>
        </p>
        {w.messages.length > 1 && (
          <div className="flex shrink-0 items-center gap-1">
            <Button size="icon" variant="ghost" aria-label="Previous email" disabled={i === 0} onClick={() => setAt(i - 1)}>
              <ChevronLeft aria-hidden />
            </Button>
            <span className="text-xs text-muted-foreground tabular-nums">
              {num(i + 1)} of {num(w.messages.length)}
            </span>
            <Button size="icon" variant="ghost" aria-label="Next email" disabled={i === w.messages.length - 1} onClick={() => setAt(i + 1)}>
              <ChevronRight aria-hidden />
            </Button>
          </div>
        )}
      </div>
      <div className="px-4 py-4 text-sm">
        <p className="font-semibold break-words">{m.subject}</p>
        <p className="mt-3 max-w-[65ch] break-words whitespace-pre-line">{m.body}</p>
      </div>
      {steps.length > 0 && (
        <div className="divide-y border-t">
          {steps.map((f, k) => (
            <Disclosure key={k} summary={`Follow-up after ${plural(f.after_days, "day")}`}>
              <p className="max-w-[65ch] text-sm break-words whitespace-pre-line">{m.follow_ups[k]}</p>
            </Disclosure>
          ))}
        </div>
      )}
      <p className="border-t px-4 py-2.5 text-xs text-muted-foreground">
        {w.own_words ? "Your words, with a greeting and sign-off added if you left them out. " : "Written by the agent, so check that it is right. "}Your business details and an opt-out link are added at the bottom.
      </p>
    </Panel>
  );
}
