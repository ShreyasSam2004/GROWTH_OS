"use client";

import { Trash2 } from "lucide-react";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { NativeSelect } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { api, useAction, useApi } from "@/lib/api";
import { day } from "@/lib/format";

type Schedule = { id: string; objective: string; every_days: number; enabled: boolean; next_run_at: string };
const EVERY: Record<number, string> = { 1: "Every day", 7: "Every week", 14: "Every two weeks", 30: "Every 30 days" };

export function Schedules({ objective }: { objective: string }) {
  const { can } = useApp();
  const list = useApi<Schedule[]>("/schedules");
  const [every, setEvery] = useState(7);
  const add = useAction(() => api("/schedules", { body: { objective, every_days: every, enabled: true } }), { success: "Scheduled", only: [["/schedules"]] });
  const edit = useAction((s: Schedule) => api(`/schedules/${s.id}`, { method: "PATCH", body: { objective: s.objective, every_days: s.every_days, enabled: s.enabled } }), { only: [["/schedules"]] });
  const remove = useAction((id: string) => api(`/schedules/${id}`, { method: "DELETE" }), { success: "Schedule removed", only: [["/schedules"]] });
  return (
    <div className="space-y-4 text-sm">
      {list.data?.map((s) => (
        <div key={s.id} className="flex items-start gap-3">
          <Switch checked={s.enabled} disabled={!can("agent")} onCheckedChange={(enabled) => edit.mutate({ ...s, enabled })} aria-label={`Schedule on: ${s.objective.slice(0, 60)}`} className="mt-0.5" />
          <div className="min-w-0 flex-1">
            <p className="line-clamp-2">{s.objective}</p>
            <p className="text-xs text-muted-foreground">
              {EVERY[s.every_days] ?? `Every ${s.every_days} days`}
              {s.enabled && `. Next on ${day(s.next_run_at)}`}
            </p>
          </div>
          {can("agent") && (
            <Button size="icon-sm" variant="ghost" aria-label="Remove schedule" onClick={() => remove.mutate(s.id)}>
              <Trash2 />
            </Button>
          )}
        </div>
      ))}
      {can("agent") && !list.data?.some((s) => s.objective === objective) && (
        <div>
          <p className="text-muted-foreground">Have the agent work on this goal again. New drafts still wait for your approval.</p>
          <div className="mt-2.5 flex gap-2">
            <NativeSelect aria-label="How often" value={every} onChange={(e) => setEvery(Number(e.target.value))} className="h-8">
              {Object.entries(EVERY).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </NativeSelect>
            <Button size="sm" variant="outline" onClick={() => add.mutate()} disabled={add.isPending}>
              Schedule
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
