"use client";

import { Plus, X } from "lucide-react";
import { useId } from "react";

import { Field, NativeSelect } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/lib/api";
import { words } from "@/lib/format";
import type { SocialOverview } from "@/lib/types";

export type Schema = {
  type?: string; $ref?: string; $defs?: Record<string, Schema>; properties?: Record<string, Schema>; items?: Schema; enum?: string[]; required?: string[]; default?: unknown;
  maxLength?: number; minLength?: number; maxItems?: number; minItems?: number; minimum?: number; maximum?: number; title?: string;
};
type Obj = Record<string, unknown>;

const LABEL: Record<string, string> = {
  negative_keywords: "Never show for", keywords: "Show when people search for", primary_text: "Main text", cta: "Button", design: "Picture", template: "Layout", headline: "Headline", points: "Points", footer: "Small text at the bottom", scenes: "Scenes", clip: "Video", scene: "What it shows", sound: "Sound", seconds: "Length in seconds", variants: "More versions to compare", audiences: "Audiences to compare",
  areas: "Areas", age_min: "Youngest age", age_max: "Oldest age", special_category: "Special category under Meta's rules",
  follow_ups: "Follow-ups if there is no reply", after_days: "Days to wait", referrer_reward: "Your customer gets", friend_reward: "Their friend gets", faqs: "Questions and answers", meta_description: "Search result description",
  show_estimator: "Show the calculator", subheadline: "Sub-headline", body: "Text", posts: "Posts",
};

/** Set by the server, or only useful for one layout. */
const HIDDEN = new Set(["media_id", "media_job", "image_hash", "image_brief", "take"]);
const CHOICE: Record<string, string> = { ai: "AI picture", statement: "One statement", photo: "Your own photo" };
export const shown = (key: string, value: Obj) => !HIDDEN.has(key) && !(key === "scene" && value.template !== undefined && value.template !== "ai") && !(key === "photo_id" && value.template !== "photo") && !(key === "points" && value.template !== undefined && value.template !== "checklist");

/** What a new, empty value of this shape looks like. */
export function blank(s: Schema, defs: Record<string, Schema> = s.$defs ?? {}): unknown {
  const r = s.$ref ? defs[s.$ref.split("/").pop()!] : s;
  if (r.default !== undefined) return r.default;
  if (r.enum) return r.enum[0];
  if (r.type === "object") return Object.fromEntries(Object.entries(r.properties ?? {}).map(([k, v]) => [k, blank(v, defs)]));
  if (r.type === "array") return Array.from({ length: r.minItems ?? 0 }, () => blank(r.items!, defs));
  if (r.type === "integer" || r.type === "number") return r.minimum ?? 0;
  if (r.type === "boolean") return false;
  return "";
}

/** Draws a form from the same rules the server checks, so character limits always match the ad platforms. */
export function SchemaForm({ schema, value, onChange, defs = schema.$defs ?? {}, only }: { schema: Schema; value: Obj; onChange: (v: Obj) => void; defs?: Record<string, Schema>; only?: string[] }) {
  return (
    <div className="grid gap-4">
      {Object.entries(schema.properties ?? {})
        .filter(([k]) => shown(k, value) && (!only || only.includes(k)))
        .map(([k, s]) => (
          <Node key={k} name={k} schema={s} defs={defs} value={value[k]} onChange={(v) => onChange({ ...value, [k]: v })} />
        ))}
    </div>
  );
}

function Node({ name, schema, defs, value, onChange }: { name: string; schema: Schema; defs: Record<string, Schema>; value: unknown; onChange: (v: unknown) => void }) {
  const id = useId();
  const s = schema.$ref ? defs[schema.$ref.split("/").pop()!] : schema;
  const label = LABEL[name] ?? words(name);
  if (name === "photo_id") return <PhotoChoice value={String(value ?? "")} onChange={onChange} />;
  if (s.type === "object" && LABEL[name])
    return (
      <fieldset className="rounded-lg border bg-background p-3">
        <legend className="px-1 text-sm font-medium">{label}</legend>
        <SchemaForm schema={s} defs={defs} value={(value as Obj) ?? {}} onChange={onChange} />
      </fieldset>
    );
  if (s.type === "object") return <SchemaForm schema={s} defs={defs} value={(value as Obj) ?? {}} onChange={onChange} />;
  if (s.type === "boolean")
    return (
      <label className="flex items-center gap-3 text-sm font-medium">
        <Switch checked={!!value} onCheckedChange={onChange} />
        {label}
      </label>
    );
  if (s.enum)
    return (
      <Field label={label} htmlFor={id}>
        <NativeSelect id={id} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
          {s.enum.map((o) => (
            <option key={o} value={o}>
              {CHOICE[o] ?? words(o.toLowerCase())}
            </option>
          ))}
        </NativeSelect>
      </Field>
    );
  if (s.type === "integer" || s.type === "number")
    return (
      <Field label={label} htmlFor={id} className="max-w-32">
        <Input id={id} type="number" min={s.minimum} max={s.maximum} value={String(value ?? "")} onChange={(e) => onChange(Number(e.target.value))} />
      </Field>
    );
  if (s.type === "array") return <List label={label} schema={s} defs={defs} value={(value as unknown[]) ?? []} onChange={onChange} />;
  return (
    <Field label={label} htmlFor={id}>
      <TextInput id={id} schema={s} value={String(value ?? "")} onChange={onChange} />
    </Field>
  );
}

function PhotoChoice({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const id = useId();
  const q = useApi<SocialOverview>("/social");
  return (
    <Field label="Photo" htmlFor={id} hint={q.data && !q.data.photos.length ? "Upload photos under Facebook & Instagram, Brand and account." : undefined}>
      <NativeSelect id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose a photo</option>
        {q.data?.photos.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </NativeSelect>
    </Field>
  );
}

function TextInput({ id, schema, value, onChange, label }: { id?: string; schema: Schema; value: string; onChange: (v: string) => void; label?: string }) {
  const max = schema.maxLength ?? 500;
  const over = value.length > max;
  const props = { id, value, "aria-label": label, "aria-invalid": over || undefined };
  return (
    <div className="flex items-start gap-2">
      {max > 125 ? <Textarea {...props} rows={max > 600 ? 5 : 2} onChange={(e) => onChange(e.target.value)} /> : <Input {...props} onChange={(e) => onChange(e.target.value)} />}
      <span className={`w-14 shrink-0 pt-2 text-right text-xs tabular-nums ${over ? "font-semibold text-destructive" : "text-muted-foreground"}`}>
        {value.length}/{max}
      </span>
    </div>
  );
}

function List({ label, schema, defs, value, onChange }: { label: string; schema: Schema; defs: Record<string, Schema>; value: unknown[]; onChange: (v: unknown[]) => void }) {
  const item = schema.items!.$ref ? defs[schema.items!.$ref.split("/").pop()!] : schema.items!;
  const set = (i: number, v: unknown) => onChange(value.map((x, j) => (j === i ? v : x)));
  const text = item.type === "string";
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1.5 text-sm font-medium">{label}</legend>
      {value.map((v, i) => {
        const remove = (
          <Button type="button" size="icon-sm" variant="ghost" aria-label={`Remove ${label.toLowerCase()} ${i + 1}`} disabled={value.length <= (schema.minItems ?? 0)} onClick={() => onChange(value.filter((_, j) => j !== i))}>
            <X />
          </Button>
        );
        return text ? (
          <div key={i} className="flex items-start gap-1">
            <div className="flex-1">
              <TextInput schema={item} label={`${label} ${i + 1}`} value={String(v ?? "")} onChange={(x) => set(i, x)} />
            </div>
            {remove}
          </div>
        ) : (
          <div key={i} className="flex items-start gap-2 rounded-lg border bg-background p-3">
            <div className="flex-1">
              <SchemaForm schema={item} defs={defs} value={(v as Obj) ?? {}} onChange={(x) => set(i, x)} />
            </div>
            {remove}
          </div>
        );
      })}
      {value.length < (schema.maxItems ?? 20) && (
        <Button type="button" size="sm" variant="outline" className="w-fit" onClick={() => onChange([...value, blank(schema.items!, defs)])}>
          <Plus aria-hidden />
          Add
        </Button>
      )}
    </fieldset>
  );
}
