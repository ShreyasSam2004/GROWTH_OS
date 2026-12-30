"use client";

import { useState, type ReactNode } from "react";

import { useApp } from "@/components/app-context";
import { Field, NativeSelect, Panel, Tag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { api, useAction } from "@/lib/api";
import { inr, words } from "@/lib/format";
import type { Policy, SocialOverview } from "@/lib/types";

export function Autopilot({ d }: { d: SocialOverview }) {
  const { can } = useApp();
  const [p, setP] = useState<Policy>(d.policy);
  const set = (x: Partial<Policy>) => setP({ ...p, ...x });
  const save = useAction((x: Policy) => api("/social/autopilot", { method: "PUT", body: { ...x, scale_limit: x.scale_limit || 0, target_cpl: x.target_cpl || null } }), { success: "Saved. This is the agent's permission from now on." });
  const changed = JSON.stringify(p) !== JSON.stringify(d.policy);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(p);
      }}
    >
      <fieldset disabled={!can("approve")} className="max-w-4xl min-w-0 space-y-5">
        <Panel>
          <div className="flex items-start justify-between gap-4">
            <div className="max-w-[60ch] min-w-0">
              <h2 className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.95rem] font-semibold">
                Let the agent work without asking each time
                {d.in_force ? <Tag tone="good">On</Tag> : <Tag>{d.paused && d.policy.enabled ? "Paused" : "Off"}</Tag>}
              </h2>
              <p className="mt-1 text-sm text-muted-foreground">{d.policy_text}</p>
              {!can("approve") && <p className="mt-2 text-sm text-muted-foreground">Only an owner or admin can change this.</p>}
            </div>
            <Switch checked={p.enabled} onCheckedChange={(enabled) => set({ enabled })} aria-label="Let the agent work without asking each time" />
          </div>
        </Panel>

        {p.enabled && (
          <>
            <Panel title="Posts">
              <div className="grid gap-5 sm:grid-cols-2">
                <Field label="When a week of posts is ready" htmlFor="a-publish">
                  <NativeSelect id="a-publish" value={p.publish} onChange={(e) => set({ publish: e.target.value as Policy["publish"] })}>
                    <option value="ask">Ask me before publishing</option>
                    <option value="auto">Publish without asking</option>
                  </NativeSelect>
                </Field>
                <Field label="Posts a week" htmlFor="a-week" hint="Set to 0 to stop planning new posts">
                  <Input id="a-week" type="number" min={0} max={14} value={p.posts_per_week} onChange={(e) => set({ posts_per_week: Number(e.target.value) })} />
                </Field>
                <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
                  {(["facebook", "instagram"] as const).map((x) => (
                    <label key={x} className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        className="size-4 accent-primary"
                        checked={p.platforms.includes(x)}
                        disabled={p.platforms.length === 1 && p.platforms[0] === x}
                        onChange={(e) => set({ platforms: (["facebook", "instagram"] as const).filter((y) => (y === x ? e.target.checked : p.platforms.includes(y))) })}
                      />
                      {words(x)}
                    </label>
                  ))}
                </div>
                <label className="flex items-center gap-3 text-sm font-medium">
                  <Switch checked={p.reels} onCheckedChange={(reels) => set({ reels })} />
                  Include reels
                </label>
              </div>
            </Panel>

            <Panel title="Adverts" note="These apply to campaigns you have already approved. The agent looks at each one once a day.">
              <div className="divide-y">
                <Rule on={p.pause_ads} set={(pause_ads) => set({ pause_ads })} title="Pause weak adverts" note="Only when the figures are clear. One advert always stays on for each audience." />
                <Rule on={p.shift_budget} set={(shift_budget) => set({ shift_budget })} title="Move budget to better audiences" note="The campaign's approved total stays the same." />
                <Rule on={p.scale} set={(scale) => set({ scale })} title="Raise the budget of successful campaigns" note="Within the limits below and your monthly marketing budget.">
                  <div className="mt-4 grid gap-4 sm:grid-cols-3">
                    <Field label="Most to add in a month (₹)" htmlFor="a-limit" hint={`${inr(d.added_this_month)} added so far this month. Your monthly budget is ${inr(d.budget.limit)}.`}>
                      <Input id="a-limit" type="number" min={1} max={Number(d.budget.limit)} required value={Number(p.scale_limit) || ""} onChange={(e) => set({ scale_limit: e.target.value })} />
                    </Field>
                    <Field label="Most a lead may cost (₹)" htmlFor="a-cpl" hint="Above this, nothing is added">
                      <Input id="a-cpl" type="number" min={1} required value={p.target_cpl ? Number(p.target_cpl) : ""} onChange={(e) => set({ target_cpl: e.target.value })} />
                    </Field>
                    <Field label="Largest single raise (%)" htmlFor="a-step" hint="Between 5 and 20">
                      <Input id="a-step" type="number" min={5} max={20} required value={p.scale_step} onChange={(e) => set({ scale_step: Number(e.target.value) })} />
                    </Field>
                  </div>
                </Rule>
                <Rule on={p.draft_campaigns} set={(draft_campaigns) => set({ draft_campaigns })} title="Prepare new campaigns when budget is unused" note="You still approve each new campaign before it can spend." />
              </div>
            </Panel>
          </>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={!changed || save.isPending}>
            {p.enabled ? "Save and allow this" : "Save"}
          </Button>
          <p className="text-xs text-muted-foreground">Saving counts as your approval and is recorded in the log. You can turn it off at any time.</p>
        </div>
      </fieldset>
    </form>
  );
}

function Rule({ on, set, title, note, children }: { on: boolean; set: (v: boolean) => void; title: string; note: string; children?: ReactNode }) {
  return (
    <div className="py-4 first:pt-0 last:pb-0">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-sm font-medium">{title}</p>
          <p className="text-sm text-muted-foreground">{note}</p>
        </div>
        <Switch checked={on} onCheckedChange={set} aria-label={title} />
      </div>
      {on && children}
    </div>
  );
}
