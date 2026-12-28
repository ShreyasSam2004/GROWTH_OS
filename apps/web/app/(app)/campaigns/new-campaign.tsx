"use client";

import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Field, Loading, NativeSelect } from "@/components/bits";
import { blank, SchemaForm, type Schema } from "@/components/schema-form";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, useAction, useApi } from "@/lib/api";
import { channelName, inr } from "@/lib/format";
import type { LandingPage, Lead } from "@/lib/types";

const CHANNELS = ["google_ads", "meta_ads", "email", "social", "referral"];

export function NewCampaign({ pages }: { pages: LandingPage[] }) {
  const router = useRouter();
  const { settings } = useApp();
  const [open, setOpen] = useState(false);
  const [channel, setChannel] = useState("google_ads");
  const [contents, setContents] = useState<Record<string, Record<string, unknown>>>({});
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const schema = useApi<Schema>(open ? `/content-schema/${channel}` : null);
  const leads = useApi<{ leads: Lead[] }>(open && channel === "email" ? "/leads?type=b2b&stage=qualified&size=100" : null);
  const reachable = leads.data?.leads.filter((l) => l.email && l.email_status !== "invalid") ?? [];
  const ads = channel === "google_ads" || channel === "meta_ads";
  const content = contents[channel] ?? (schema.data ? (blank(schema.data) as Record<string, unknown>) : {});
  const free = Number(settings.monthly_budget) - Number(settings.budget_committed) - Number(settings.budget_spent);
  const create = useAction((f: Record<string, FormDataEntryValue>) =>
    api<{ id: string }>("/campaigns", {
      body: { name: f.name, channel, segment: channel === "email" ? "b2b" : "b2c", content, budget_total: ads ? f.budget : 0, days: ads ? Number(f.days) : 30, landing_page_id: ads ? f.page || null : null, lead_ids: [...chosen] },
    }), { success: "Draft saved", onSuccess: (r) => router.push(`/campaigns/${r.id}`) });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button />}>
        <Plus aria-hidden />
        New campaign
      </DialogTrigger>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Write a campaign yourself</DialogTitle>
          <DialogDescription>It is saved as a draft. Nothing goes out until it is approved.</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-5"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate(Object.fromEntries(new FormData(e.currentTarget)));
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Channel" htmlFor="c-channel">
              <NativeSelect id="c-channel" value={channel} onChange={(e) => setChannel(e.target.value)}>
                {CHANNELS.map((c) => (
                  <option key={c} value={c}>
                    {channelName(c)}
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="Name" htmlFor="c-name" hint="Only your team sees this">
              <Input id="c-name" name="name" required minLength={3} maxLength={120} />
            </Field>
            {ads && (
              <>
                <Field label="Total budget (₹)" htmlFor="c-budget" hint={`${inr(Math.max(0, free))} is free this month`}>
                  <Input id="c-budget" name="budget" type="number" min={1} required />
                </Field>
                <Field label="Days to run" htmlFor="c-days">
                  <Input id="c-days" name="days" type="number" min={1} max={90} defaultValue={30} required />
                </Field>
                <Field label="Page people land on" htmlFor="c-page" className="sm:col-span-2">
                  <NativeSelect id="c-page" name="page" required defaultValue="">
                    <option value="" disabled>
                      {pages.length ? "Choose a page" : "Create a page first"}
                    </option>
                    {pages.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.title}
                        {p.status !== "published" && " (not published yet)"}
                      </option>
                    ))}
                  </NativeSelect>
                </Field>
              </>
            )}
          </div>
          {schema.data ? <SchemaForm key={channel} schema={schema.data} value={content} onChange={(v) => setContents({ ...contents, [channel]: v })} /> : <Loading rows={3} />}
          {channel === "email" && (
            <fieldset>
              <legend className="mb-1 text-sm font-medium">Who gets it</legend>
              <p className="mb-2 text-xs text-muted-foreground">
                Qualified businesses with an email address. Write {"{name}"} and {"{company}"} where theirs should appear.
              </p>
              <div className="max-h-48 overflow-y-auto rounded-lg border">
                {reachable.map((l) => (
                  <label key={l.id} className="flex items-center gap-2.5 px-3 py-1.5 text-sm hover:bg-muted">
                    <Checkbox
                      checked={chosen.has(l.id)}
                      onCheckedChange={(on) => {
                        const next = new Set(chosen);
                        if (on) next.add(l.id);
                        else next.delete(l.id);
                        setChosen(next);
                      }}
                    />
                    <span className="flex-1 truncate">{l.name}</span>
                    <span className="truncate text-xs text-muted-foreground">{l.email}</span>
                  </label>
                ))}
                {leads.data && !reachable.length && <p className="p-3 text-sm text-muted-foreground">No qualified business has a usable email address. Ask the agent to find some.</p>}
              </div>
            </fieldset>
          )}
          <DialogFooter>
            <Button type="submit" disabled={create.isPending || !schema.data || (channel === "email" && !chosen.size)}>
              Save draft
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
