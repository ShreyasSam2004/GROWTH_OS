"use client";

import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import { Field, NativeSelect, Tag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction } from "@/lib/api";
import { CHANNEL } from "@/lib/format";

export type Profile = {
  website: string; description: string; products: string[]; customer_types: string[]; locations: string[]; pricing_notes: string; avg_deal_b2b: string; avg_deal_b2c: string; brand_voice: string;
  objectives: string; channels: string[]; monthly_budget: number; intelligence: Intelligence | Record<string, never>; confirmed_at: string | null; industry: string; name: string;
};
export type Intelligence = {
  customer_profiles: { name: string; kind: "b2b" | "b2c"; description: string; pains: string[]; best_channels: string[] }[]; selling_points: string[]; facts: { statement: string; basis: "website" | "owner" | "inferred" }[];
  competitor_positioning: string; opportunities: string[]; suggested_strategy: string; note?: string; generated_by?: string;
};

export const lines = (v: string) => v.split("\n").map((x) => x.trim()).filter(Boolean);

/** A list edited as plain lines. Keeps the raw text so the cursor never jumps. */
export function LinesInput({ id, value, onChange, placeholder, rows = 3 }: { id?: string; value: string[]; onChange: (v: string[]) => void; placeholder?: string; rows?: number }) {
  const [text, setText] = useState(value.join("\n"));
  return (
    <Textarea
      id={id}
      rows={rows}
      value={text}
      placeholder={placeholder}
      onChange={(e) => {
        setText(e.target.value);
        onChange(lines(e.target.value));
      }}
    />
  );
}

const CHANNELS = ["email", "google_ads", "meta_ads", "seo", "whatsapp", "social", "referral"];

export function BusinessForm({ profile, onSaved, submit }: { profile: Profile; onSaved?: () => void; submit: string }) {
  const [p, setP] = useState(profile);
  const set = <K extends keyof Profile>(k: K, v: Profile[K]) => setP((x) => ({ ...x, [k]: v }));
  const save = useAction(
    () =>
      api("/profile", {
        method: "PUT",
        body: { website: p.website, description: p.description, products: p.products, customer_types: p.customer_types, locations: p.locations, pricing_notes: p.pricing_notes, avg_deal_b2b: p.avg_deal_b2b || 0, avg_deal_b2c: p.avg_deal_b2c || 0, brand_voice: p.brand_voice, objectives: p.objectives, channels: p.channels, monthly_budget: p.monthly_budget || 0 },
      }),
    { onSuccess: onSaved, success: onSaved ? undefined : "Saved" },
  );
  return (
    <form
      className="grid gap-6"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <Field label="Website" htmlFor="website" hint="Optional. We read the public pages to learn what you offer.">
        <Input id="website" value={p.website} onChange={(e) => set("website", e.target.value)} placeholder="https://" maxLength={300} />
      </Field>
      <Field label="What does your business do?" htmlFor="description">
        <Textarea id="description" value={p.description} onChange={(e) => set("description", e.target.value)} rows={3} maxLength={3000} required />
      </Field>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Products and services" htmlFor="products" hint="One per line">
          <LinesInput id="products" value={p.products} onChange={(v) => set("products", v)} />
        </Field>
        <Field label="Who do you sell to?" htmlFor="customers" hint="One per line, for example Homeowners or Factories">
          <LinesInput id="customers" value={p.customer_types} onChange={(v) => set("customer_types", v)} />
        </Field>
        <Field label="Where do you work?" htmlFor="locations" hint="Cities or areas, one per line">
          <LinesInput id="locations" value={p.locations} onChange={(v) => set("locations", v)} />
        </Field>
        <Field label="How does pricing work?" htmlFor="pricing" hint="The assistant only quotes what you write here">
          <Textarea id="pricing" value={p.pricing_notes} onChange={(e) => set("pricing_notes", e.target.value)} maxLength={2000} rows={3} />
        </Field>
        <Field label="Average sale to a business (₹)" htmlFor="b2b" hint="Leave at 0 if you do not sell to businesses">
          <Input id="b2b" type="number" min={0} value={p.avg_deal_b2b && Number(p.avg_deal_b2b)} onChange={(e) => set("avg_deal_b2b", e.target.value)} />
        </Field>
        <Field label="Average sale to an individual (₹)" htmlFor="b2c">
          <Input id="b2c" type="number" min={0} value={p.avg_deal_b2c && Number(p.avg_deal_b2c)} onChange={(e) => set("avg_deal_b2c", e.target.value)} />
        </Field>
        <Field label="Monthly marketing budget (₹)" htmlFor="budget" hint="A hard limit. Campaigns that would pass it are refused.">
          <Input id="budget" type="number" min={0} value={p.monthly_budget} onChange={(e) => set("monthly_budget", Number(e.target.value))} />
        </Field>
        <Field label="How should you sound?" htmlFor="voice">
          <Input id="voice" value={p.brand_voice} onChange={(e) => set("brand_voice", e.target.value)} placeholder="Clear, friendly, no pressure" maxLength={500} />
        </Field>
      </div>
      <Field label="What would a good quarter look like?" htmlFor="objectives">
        <Input id="objectives" value={p.objectives} onChange={(e) => set("objectives", e.target.value)} placeholder="More qualified enquiries and booked visits" maxLength={1000} />
      </Field>
      <fieldset>
        <legend className="mb-2 text-sm font-medium">Channels the agent may use</legend>
        <div className="flex flex-wrap gap-x-6 gap-y-2.5">
          {CHANNELS.map((c) => (
            <label key={c} className="flex items-center gap-2 text-sm">
              <Checkbox checked={p.channels.includes(c)} onCheckedChange={(on) => set("channels", on ? [...p.channels, c] : p.channels.filter((x) => x !== c))} />
              {CHANNEL[c]}
            </label>
          ))}
        </div>
      </fieldset>
      <Button type="submit" size="lg" className="w-fit" disabled={save.isPending}>
        {save.isPending ? "Saving…" : submit}
      </Button>
    </form>
  );
}

const BASIS = { website: "From your website", owner: "From what you wrote", inferred: "Our assumption" };

/** Everything the AI concluded, open to correction. Only facts the owner ticks may be stated to customers. */
export function IntelligenceEditor({ value, onDone, submit }: { value: Intelligence; onDone?: () => void; submit: string }) {
  const [v, setV] = useState(value);
  const [ok, setOk] = useState(() => new Set(value.facts.filter((f) => f.basis !== "inferred").map((f) => f.statement)));
  const save = useAction(() => api("/profile/confirm", { body: { intelligence: v, confirmed_facts: [...ok] } }), { onSuccess: onDone, success: onDone ? undefined : "Profile confirmed" });
  const profile = (i: number, change: Partial<Intelligence["customer_profiles"][number]>) => setV({ ...v, customer_profiles: v.customer_profiles.map((c, j) => (j === i ? { ...c, ...change } : c)) });
  return (
    <form
      className="grid gap-8"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      {v.note && <p className="rounded-lg bg-attention-soft px-4 py-3 text-sm text-attention">{v.note}</p>}
      <section>
        <h2 className="text-lg font-semibold">Are these facts right?</h2>
        <p className="mt-1 max-w-[65ch] text-sm text-muted-foreground">The assistant tells customers only what you tick here. Assumptions start unticked.</p>
        <ul className="mt-4 divide-y rounded-lg border bg-card">
          {v.facts.map((f) => (
            <li key={f.statement}>
              <label className="flex cursor-pointer items-start gap-3 px-4 py-3 text-sm">
                <Checkbox
                  className="mt-0.5"
                  checked={ok.has(f.statement)}
                  onCheckedChange={(on) => {
                    const next = new Set(ok);
                    if (on) next.add(f.statement);
                    else next.delete(f.statement);
                    setOk(next);
                  }}
                />
                <span className="flex-1">{f.statement}</span>
                <Tag tone={f.basis === "inferred" ? "wait" : "plain"}>{BASIS[f.basis]}</Tag>
              </label>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h2 className="text-lg font-semibold">Your ideal customers</h2>
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          {v.customer_profiles.map((c, i) => (
            <div key={i} className="grid gap-3 rounded-lg border bg-card p-4">
              <div className="flex gap-2">
                <Input aria-label="Customer group" value={c.name} onChange={(e) => profile(i, { name: e.target.value })} className="font-medium" required />
                <NativeSelect aria-label="Type" value={c.kind} onChange={(e) => profile(i, { kind: e.target.value as "b2b" | "b2c" })} className="w-36 shrink-0 basis-36">
                  <option value="b2b">Businesses</option>
                  <option value="b2c">Individuals</option>
                </NativeSelect>
                <Button type="button" variant="ghost" size="icon" aria-label={`Remove ${c.name}`} onClick={() => setV({ ...v, customer_profiles: v.customer_profiles.filter((_, j) => j !== i) })}>
                  <Trash2 />
                </Button>
              </div>
              <Textarea aria-label="Description" value={c.description} onChange={(e) => profile(i, { description: e.target.value })} rows={2} />
              <Field label="What troubles them" hint="One per line">
                <LinesInput value={c.pains} onChange={(pains) => profile(i, { pains })} rows={2} />
              </Field>
            </div>
          ))}
        </div>
        <Button type="button" variant="outline" className="mt-3" onClick={() => setV({ ...v, customer_profiles: [...v.customer_profiles, { name: "", kind: "b2c", description: "", pains: [], best_channels: [] }] })}>
          <Plus aria-hidden />
          Add a customer group
        </Button>
      </section>
      <section className="grid gap-5 lg:grid-cols-2">
        <Field label="Why customers choose you" hint="One per line">
          <LinesInput value={v.selling_points} onChange={(selling_points) => setV({ ...v, selling_points })} rows={4} />
        </Field>
        <Field label="Opportunities" hint="One per line">
          <LinesInput value={v.opportunities} onChange={(opportunities) => setV({ ...v, opportunities })} rows={4} />
        </Field>
        <Field label="How to stand apart from competitors" htmlFor="compete">
          <Textarea id="compete" value={v.competitor_positioning} onChange={(e) => setV({ ...v, competitor_positioning: e.target.value })} rows={4} />
        </Field>
        <Field label="Suggested strategy" htmlFor="strategy">
          <Textarea id="strategy" value={v.suggested_strategy} onChange={(e) => setV({ ...v, suggested_strategy: e.target.value })} rows={4} />
        </Field>
      </section>
      <Button type="submit" size="lg" className="w-fit" disabled={save.isPending}>
        {save.isPending ? "Saving…" : submit}
      </Button>
    </form>
  );
}
