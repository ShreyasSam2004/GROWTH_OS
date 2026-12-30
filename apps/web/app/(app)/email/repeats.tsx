"use client";

import { Pause, Play, Trash2 } from "lucide-react";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Panel, Status } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, useAction } from "@/lib/api";
import { day } from "@/lib/format";
import type { EmailRepeat } from "@/lib/types";

export const every = (days: number) => ({ 1: "Every day", 7: "Every week", 14: "Every 2 weeks", 30: "Every month" })[days] ?? `Every ${days} days`;

export function Repeats({ rows }: { rows: EmailRepeat[] }) {
  return (
    <Panel title="Repeating emails" note="Each time, the agent looks for people who match and have not had this email yet.">
      <ul className="divide-y">
        {rows.map((r) => (
          <Repeat key={r.id} r={r} />
        ))}
      </ul>
    </Panel>
  );
}

function Repeat({ r }: { r: EmailRepeat }) {
  const { can } = useApp();
  const [removing, setRemoving] = useState(false);
  const change = useAction((enabled: boolean) => api(`/email/repeats/${r.id}`, { method: "PATCH", body: { enabled } }), { success: (_, on) => (on ? "Running again" : "Paused") });
  const remove = useAction(() => api(`/email/repeats/${r.id}`, { method: "DELETE" }), { success: "Repeat removed", onSuccess: () => setRemoving(false) });
  const allowed = can("campaigns") && (!r.auto_send || can("approve"));
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 py-3 text-sm first:pt-0 last:pb-0">
      <div className="min-w-0 flex-1 basis-80">
        <p className="max-w-[70ch] font-medium">{r.request}</p>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
          {!r.enabled && <Status value="paused" />}
          <span>
            {every(r.every_days)}
            {r.enabled && `, next on ${day(r.next_run_at)}`}. {r.auto_send ? `Sends up to ${r.max_emails} each time without asking.` : "Asks you each time."}
          </span>
        </p>
        {r.last && (r.last.error || r.last.summary) && (
          <p className={`mt-1 ${r.last.error ? "text-destructive" : "text-muted-foreground"}`}>
            Last time: {r.last.error || r.last.summary}
          </p>
        )}
      </div>
      {can("campaigns") && (
        <div className="flex gap-1">
          {(allowed || r.enabled) && (
            <Button size="sm" variant="outline" disabled={change.isPending} onClick={() => change.mutate(!r.enabled)}>
              {r.enabled ? <Pause aria-hidden /> : <Play aria-hidden />}
              {r.enabled ? "Pause" : "Resume"}
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => setRemoving(true)}>
            <Trash2 aria-hidden />
            Remove
          </Button>
        </div>
      )}
      <Dialog open={removing} onOpenChange={setRemoving}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Stop repeating this email?</DialogTitle>
            <DialogDescription>No new ones are prepared. Emails you already approved, and their follow-ups, still go out.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Keep it</DialogClose>
            <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate()}>
              Stop repeating
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </li>
  );
}
