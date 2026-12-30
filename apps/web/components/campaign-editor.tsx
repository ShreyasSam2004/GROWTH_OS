"use client";

import { Trash2 } from "lucide-react";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Field, Loading } from "@/components/bits";
import { Disclosure } from "@/components/disclosure";
import { SchemaForm, type Schema } from "@/components/schema-form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction, useApi } from "@/lib/api";
import { fromField, toField } from "@/lib/format";
import type { CampaignDetail } from "@/lib/types";

/** Changes a campaign before it launches. `saved` runs after a save, for a page that asks for approval again by itself. */
export function CampaignEditor({ c, done, saved }: { c: CampaignDetail; done: () => void; saved?: () => void }) {
  const { now } = useApp();
  const schema = useApi<Schema>(`/content-schema/${c.channel}`);
  const [name, setName] = useState(c.name);
  const [content, setContent] = useState(c.content);
  const [budget, setBudget] = useState(String(Number(c.budget_total)));
  const [days, setDays] = useState(String(c.audience.days ?? 30));
  const [messages, setMessages] = useState<Record<string, { subject: string; body: string }>>({});
  const ads = Number(c.budget_total) > 0;
  const email = c.channel === "email" && c.messages.length > 0;
  const same = email && c.audience.same_words === true; // one text, filled in for each person
  const [at, setAt] = useState(c.audience.send_at ? toField(c.audience.send_at) : "");
  const [planned] = useState(at);
  const save = useAction(() => api(`/campaigns/${c.id}`, { method: "PATCH", body: { name, content, messages: same ? {} : messages, ...(email && at !== planned ? { send_at: at ? fromField(at) : "" } : {}), ...(ads ? { budget_total: budget, days: Number(days) } : {}) } }), {
    success: saved ? "Saved" : "Saved as a draft. Send it for approval when ready.",
    onSuccess: () => {
      done();
      saved?.();
    },
  });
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
        {email && (
          <Field label="When to send" htmlFor="ed-at" hint="Leave empty to send as soon as it is approved.">
            <Input id="ed-at" type="datetime-local" min={toField(now)} value={at} onChange={(e) => setAt(e.target.value)} />
          </Field>
        )}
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
      {schema.data ? <SchemaForm schema={schema.data} value={content} onChange={setContent} only={email && !same ? ["follow_ups"] : undefined} /> : <Loading rows={3} />}
      {same && <p className="-mt-3 text-xs text-muted-foreground">{"Write {name} where each person's name should go."}</p>}
      {email && (
        <fieldset>
          <legend className="mb-2 text-sm font-medium">{same ? "Who gets it" : "Each person's email"}</legend>
          <div className="max-h-96 divide-y overflow-y-auto rounded-lg border">
            {c.messages.map((m) => {
              const remove = (
                <Button type="button" size="sm" variant="ghost" className="w-fit" disabled={drop.isPending} onClick={() => drop.mutate(m.id)}>
                  <Trash2 aria-hidden />
                  Do not email them
                </Button>
              );
              if (same)
                return (
                  <div key={m.id} className="flex flex-wrap items-center justify-between gap-x-4 px-4 py-2 text-sm">
                    <span className="min-w-0 truncate">
                      <span className="font-medium">{m.lead}</span> <span className="text-muted-foreground">{m.to_address}</span>
                    </span>
                    {remove}
                  </div>
                );
              const v = messages[m.id] ?? { subject: m.subject, body: m.body };
              const set = (x: Partial<typeof v>) => setMessages({ ...messages, [m.id]: { ...v, ...x } });
              return (
                <Disclosure key={m.id} summary={m.lead} note={m.to_address}>
                  <div className="grid gap-2">
                    <Input aria-label={`Subject for ${m.lead}`} value={v.subject} onChange={(e) => set({ subject: e.target.value })} />
                    <Textarea aria-label={`Email to ${m.lead}`} rows={8} value={v.body} onChange={(e) => set({ body: e.target.value })} />
                    {remove}
                  </div>
                </Disclosure>
              );
            })}
          </div>
        </fieldset>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending || !schema.data}>
          {saved ? "Save" : "Save draft"}
        </Button>
        <Button type="button" variant="ghost" onClick={done}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
