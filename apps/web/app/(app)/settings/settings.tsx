"use client";

import { Plus, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type ReactNode } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Field, Load, NativeSelect, PageHead, Panel, Tag } from "@/components/bits";
import { BusinessForm, IntelligenceEditor, type Intelligence, type Profile } from "@/components/business-profile";
import { CopyButton } from "@/components/copy-button";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction, useApi } from "@/lib/api";
import { day, dayTime, words } from "@/lib/format";
import type { Settings } from "@/lib/types";

const TABS = [
  ["business", "Business"],
  ["knowledge", "Knowledge"],
  ["limits", "Budget and limits"],
  ["scoring", "Scoring"],
  ["channels", "Chat and visits"],
  ["team", "Team"],
  ["privacy", "Privacy and log"],
] as const;

export function SettingsView() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = params.get("tab") ?? "business";
  const { settings, can } = useApp();
  const admin = can("settings");
  return (
    <>
      <PageHead title="Settings" note={admin ? undefined : "Only owners and admins can change these."} />
      <nav aria-label="Settings sections" className="mb-6 flex gap-1 overflow-x-auto border-b">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" aria-current={tab === k ? "page" : undefined} onClick={() => router.replace(`/settings?tab=${k}`, { scroll: false })} className={`-mb-px border-b-2 px-3 py-2.5 text-sm whitespace-nowrap outline-none focus-visible:ring-3 focus-visible:ring-ring/50 ${tab === k ? "border-primary font-semibold" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
            {label}
          </button>
        ))}
      </nav>
      <fieldset disabled={!admin && tab !== "privacy"} className="min-w-0 max-w-4xl space-y-5">
        {tab === "business" && <Business />}
        {tab === "knowledge" && <Knowledge />}
        {tab === "limits" && <Limits s={settings} />}
        {tab === "scoring" && <Scoring s={settings} />}
        {tab === "channels" && <Channels s={settings} />}
        {tab === "team" && <Team />}
        {tab === "privacy" && <Privacy s={settings} />}
      </fieldset>
    </>
  );
}

const useSave = (success = "Saved") => useAction((body: Partial<Record<keyof Settings, unknown>>) => api("/settings", { method: "PATCH", body }), { success });

function Business() {
  const q = useApi<Profile>("/profile");
  const [found, setFound] = useState<Intelligence | null>(null);
  const analyse = useAction(() => api<Intelligence>("/profile/analyse", { method: "POST" }), { onSuccess: setFound, success: "Analysis ready. Check it below." });
  return (
    <Load query={q} rows={6}>
      {(p) => {
        const known = found ?? (p.intelligence.facts ? (p.intelligence as Intelligence) : null);
        return (
          <>
            <Panel title="Business details">
              <BusinessForm profile={p} submit="Save details" />
            </Panel>
            <Panel
              title="What the AI understands"
              note={p.confirmed_at ? `You confirmed this on ${day(p.confirmed_at)}. Analyse again after changing your details.` : undefined}
              action={
                <Button size="sm" variant="outline" disabled={analyse.isPending} onClick={() => analyse.mutate()}>
                  {analyse.isPending ? "Analysing…" : "Analyse again"}
                </Button>
              }
            >
              {known ? <IntelligenceEditor key={found ? "new" : "saved"} value={known} submit="Confirm" /> : <Empty title="Not analysed yet" />}
            </Panel>
          </>
        );
      }}
    </Load>
  );
}

type Item = { id: string; kind: string; title: string; content: string; source: string; status: string; created_at: string };

function Knowledge() {
  const q = useApi<Item[]>("/knowledge");
  const [editing, setEditing] = useState<Partial<Item> | null>(null);
  const save = useAction((status: string) => api(editing?.id ? `/knowledge/${editing.id}` : "/knowledge", { method: editing?.id ? "PUT" : "POST", body: { kind: ["fact", "faq", "document"].includes(editing?.kind ?? "") ? editing!.kind : "faq", title: editing!.title, content: editing!.content, status } }), { success: "Saved", onSuccess: () => setEditing(null) });
  const remove = useAction((id: string) => api(`/knowledge/${id}`, { method: "DELETE" }), { success: "Removed", onSuccess: () => setEditing(null) });
  return (
    <Panel
      title="What the assistant may tell customers"
      note="It answers only from approved items. When something is not here, it says so and offers a person."
      action={
        <Button size="sm" onClick={() => setEditing({ kind: "faq", title: "", content: "" })}>
          <Plus aria-hidden />
          Add
        </Button>
      }
    >
      <Load query={q} rows={5}>
        {(items) => (
          <ul className="divide-y">
            {items.map((k) => (
              <li key={k.id} className="flex items-start justify-between gap-4 py-3 text-sm first:pt-0 last:pb-0">
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-2 font-medium">
                    {k.title}
                    {k.status === "draft" && <Tag tone="wait">Suggestion, not used yet</Tag>}
                    {k.kind === "memory" && <Tag>Learned</Tag>}
                  </p>
                  {k.content !== k.title && <p className="mt-0.5 line-clamp-2 text-muted-foreground">{k.content}</p>}
                </div>
                <Button size="sm" variant={k.status === "draft" ? "outline" : "ghost"} onClick={() => setEditing(k)}>
                  {k.status === "draft" ? "Review" : "Edit"}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Load>
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{editing?.id ? "Edit answer" : "Add an answer"}</DialogTitle>
          </DialogHeader>
          <Field label="Question or topic" htmlFor="k-title">
            <Input id="k-title" value={editing?.title ?? ""} onChange={(e) => setEditing({ ...editing, title: e.target.value })} maxLength={300} />
          </Field>
          <Field label="What is true" htmlFor="k-content">
            <Textarea id="k-content" rows={5} value={editing?.content ?? ""} onChange={(e) => setEditing({ ...editing, content: e.target.value })} maxLength={10000} />
          </Field>
          <DialogFooter>
            {editing?.id && (
              <Button variant="destructive" className="sm:mr-auto" onClick={() => remove.mutate(editing.id!)}>
                <Trash2 aria-hidden />
                Remove
              </Button>
            )}
            <Button disabled={(editing?.title?.length ?? 0) < 2 || (editing?.content?.length ?? 0) < 2 || save.isPending} onClick={() => save.mutate("approved")}>
              Approve and use
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Panel>
  );
}

function Limits({ s }: { s: Settings }) {
  const save = useSave();
  const number = (k: keyof Settings, label: string, hint: string, props = {}) => (
    <Field label={label} hint={hint} htmlFor={k}>
      <Input id={k} name={k} type="number" min={0} required defaultValue={Number(s[k])} {...props} />
    </Field>
  );
  const [pause, setPause] = useState(s.auto_pause);
  const [follow, setFollow] = useState(s.auto_follow_up);
  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        const f = Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, Number(v)]));
        save.mutate({ ...f, auto_pause: pause, auto_follow_up: follow });
      }}
    >
      <Panel title="Money" note="These are enforced by the system, whatever the AI decides.">
        <div className="grid gap-5 sm:grid-cols-3">
          {number("monthly_budget", "Marketing budget a month (₹)", "Campaigns beyond this are refused")}
          {number("monthly_api_limit", "Data and AI costs a month (₹)", "Lookups and AI stop at this amount")}
          {number("run_cost_limit", "Most one agent run may cost (₹)", "Data and AI only, not advertising", { min: 1 })}
        </div>
      </Panel>
      <Panel title="What may happen without asking you">
        <div className="space-y-5">
          <Toggle label="Send approved follow-ups" hint="Follow-ups you approved with a campaign go out on schedule. They stop on a reply, a booking or an opt-out." checked={follow} onChange={setFollow} />
          <Toggle label="Pause ads that bring nothing" hint="Pauses a campaign that has spent the amount below without one qualified lead. It never starts or increases anything." checked={pause} onChange={setPause} />
          <div className="grid gap-5 sm:grid-cols-3">
            {number("auto_pause_min_spend", "Pause after spending (₹)", "At least ₹500", { min: 500, disabled: !pause })}
            {number("email_daily_cap", "Most emails a day", "Protects your sending reputation", { min: 1, max: 500 })}
          </div>
        </div>
      </Panel>
      <Button type="submit" disabled={save.isPending}>
        Save limits
      </Button>
    </form>
  );
}

function Toggle({ label, hint, checked, onChange }: { label: string; hint: ReactNode; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex max-w-[65ch] items-start gap-3 text-sm">
      <Switch className="mt-0.5" checked={checked} onCheckedChange={onChange} />
      <span>
        <span className="font-medium">{label}</span>
        <span className="block text-muted-foreground">{hint}</span>
      </span>
    </label>
  );
}

const ASSUMPTION: Record<string, [string, string]> = {
  yield_kwh_per_kw_year: ["Yearly output of 1 kW", "kWh"], tariff_residential: ["Home electricity tariff", "₹ per kWh"], tariff_commercial: ["Business electricity tariff", "₹ per kWh"], roof_m2_per_kw: ["Roof needed for 1 kW", "m²"],
  usable_roof_share: ["Share of a roof that can be used", "0 to 1"], cost_per_kw_residential: ["Home system cost for 1 kW", "₹"], cost_per_kw_commercial: ["Business system cost for 1 kW", "₹"], bill_offset_cap: ["Most of the bill solar can cover", "0 to 1"],
  degradation_per_year: ["Yearly loss of output", "0 to 1"], tariff_growth_per_year: ["Yearly tariff increase", "0 to 1"], subsidy_per_kw_first_2kw: ["Subsidy for each of the first 2 kW", "₹"], subsidy_third_kw: ["Subsidy for the third kW", "₹"], life_years: ["System life", "years"],
};

function Scoring({ s }: { s: Settings }) {
  const save = useSave("Saved. New scores apply as customers are updated.");
  const [w, setW] = useState(s.scoring);
  const [at, setAt] = useState(s.qualify_at);
  const [a, setA] = useState(s.assumptions);
  return (
    <>
      <Panel title="How fit is scored" note="Raise what matters most to you. Weights are relative, so they do not need to add up to 100.">
        <div className="grid gap-8 sm:grid-cols-2">
          {(["b2b", "b2c"] as const).map((k) => {
            const total = Object.values(w[k]).reduce((x, y) => x + y, 0) || 1;
            return (
              <div key={k}>
                <h3 className="mb-3 font-sans text-sm font-semibold">{k === "b2b" ? "Businesses" : "Individuals"}</h3>
                <div className="space-y-3">
                  {Object.entries(w[k]).map(([f, v]) => (
                    <div key={f} className="grid grid-cols-[1fr_7rem_2.5rem] items-center gap-3 text-sm">
                      <label htmlFor={`${k}-${f}`}>{s.scoring_labels[f] ?? words(f)}</label>
                      <input id={`${k}-${f}`} type="range" min={0} max={50} value={v} onChange={(e) => setW({ ...w, [k]: { ...w[k], [f]: Number(e.target.value) } })} className="w-full accent-primary" />
                      <span className="text-right text-muted-foreground tabular-nums">{Math.round((v / total) * 100)}%</span>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
        <Field label="Mark a new prospect as qualified from a score of" htmlFor="qualify" className="mt-6 max-w-72">
          <Input id="qualify" type="number" min={30} max={95} value={at} onChange={(e) => setAt(Number(e.target.value))} />
        </Field>
        <Button className="mt-5" disabled={save.isPending} onClick={() => save.mutate({ scoring: w, qualify_at: at })}>
          Save scoring
        </Button>
      </Panel>
      {a && (
        <Panel title="Calculator assumptions" note="Used for every estimate and shown to customers next to the result. The starting values are planning figures. Replace them with your own prices and current tariffs.">
          <div className="grid gap-4 sm:grid-cols-2">
            {Object.entries(a).map(([k, v]) => (
              <Field key={k} label={ASSUMPTION[k]?.[0] ?? words(k)} hint={ASSUMPTION[k]?.[1]} htmlFor={`a-${k}`}>
                <Input id={`a-${k}`} type="number" min={0} step="any" value={v} onChange={(e) => setA({ ...a, [k]: Number(e.target.value) })} />
              </Field>
            ))}
          </div>
          <Button className="mt-5" disabled={save.isPending} onClick={() => save.mutate({ assumptions: a })}>
            Save assumptions
          </Button>
        </Panel>
      )}
    </>
  );
}

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function Channels({ s }: { s: Settings }) {
  const save = useSave();
  const [h, setH] = useState(s.hours);
  const snippet = `<script src="${s.embed_url}" data-key="${s.org.widget_key}" defer></script>`;
  return (
    <>
      <Panel title="Chat on your website" note="Paste this before </body> on every page. Visitors can choose English or Tamil.">
        <pre className="overflow-x-auto rounded-lg bg-muted p-3 text-xs">
          <code>{snippet}</code>
        </pre>
        <div className="mt-3 flex gap-2">
          <CopyButton text={snippet} label="Copy code" />
          <Button size="sm" variant="ghost" nativeButton={false} render={<a href={`/widget?key=${s.org.widget_key}`} target="_blank" rel="noreferrer" />}>
            Try the chat
          </Button>
        </div>
      </Panel>
      <Panel title="When can people book?" note={`Times are in ${s.org.timezone.replace("_", " ")}.`}>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {DAYS.map((d, i) => (
            <label key={d} className="flex items-center gap-2 text-sm">
              <Checkbox checked={h.days.includes(i)} onCheckedChange={(on) => setH({ ...h, days: on ? [...h.days, i].sort() : h.days.filter((x) => x !== i) })} />
              {d}
            </label>
          ))}
        </div>
        <div className="mt-5 grid gap-4 sm:grid-cols-4">
          <Field label="From" htmlFor="h-start">
            <Input id="h-start" type="time" value={h.start} onChange={(e) => setH({ ...h, start: e.target.value })} />
          </Field>
          <Field label="Until" htmlFor="h-end">
            <Input id="h-end" type="time" value={h.end} onChange={(e) => setH({ ...h, end: e.target.value })} />
          </Field>
          <Field label="Notice (hours)" htmlFor="h-notice">
            <Input id="h-notice" type="number" min={0} max={168} value={h.notice_hours} onChange={(e) => setH({ ...h, notice_hours: Number(e.target.value) })} />
          </Field>
          <Field label="Days ahead" htmlFor="h-days">
            <Input id="h-days" type="number" min={1} max={30} value={h.horizon_days} onChange={(e) => setH({ ...h, horizon_days: Number(e.target.value) })} />
          </Field>
        </div>
        <Button className="mt-5" disabled={save.isPending} onClick={() => save.mutate({ hours: h })}>
          Save hours
        </Button>
      </Panel>
      <Panel title="Your postal address" note="Added to the foot of every marketing email. Many countries require it, and live emails are not sent without it.">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate({ postal_address: new FormData(e.currentTarget).get("address") });
          }}
        >
          <Textarea name="address" aria-label="Postal address" defaultValue={s.postal_address} maxLength={300} rows={2} />
          <Button type="submit" className="mt-3" disabled={save.isPending}>
            Save address
          </Button>
        </form>
      </Panel>
    </>
  );
}

type Member = { id: string; user_id: string; name: string; email: string; role: string };
const ROLES = [
  ["admin", "Admin", "Everything, including approving spend"],
  ["marketer", "Marketer", "Runs the agent and drafts campaigns, but cannot approve them"],
  ["sales", "Sales", "Customers, conversations and visits"],
  ["viewer", "Viewer", "Can look, but not change anything"],
];

function Team() {
  const q = useApi<Member[]>("/team");
  const [password, setPassword] = useState<{ email: string; value: string } | null>(null);
  const add = useAction((b: Record<string, FormDataEntryValue>) => api<{ temporary_password: string | null }>("/team", { body: b }), { success: "Added to your team", onSuccess: (r, b) => r.temporary_password && setPassword({ email: String(b.email), value: r.temporary_password }) });
  const role = useAction(({ id, role }: { id: string; role: string }) => api(`/team/${id}`, { method: "PATCH", body: { role } }), { success: "Role changed" });
  const remove = useAction((id: string) => api(`/team/${id}`, { method: "DELETE" }), { success: "Removed from your team" });
  return (
    <>
      <Panel title="Team">
        <Load query={q} rows={3}>
          {(rows) => (
            <ul className="divide-y">
              {rows.map((m) => (
                <li key={m.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm first:pt-0 last:pb-0">
                  <div className="min-w-0">
                    <p className="font-medium">{m.name}</p>
                    <p className="text-muted-foreground">{m.email}</p>
                  </div>
                  {m.role === "owner" ? (
                    <Tag tone="good">Owner</Tag>
                  ) : (
                    <div className="flex items-center gap-1">
                      <NativeSelect aria-label={`Role of ${m.name}`} className="w-32" value={m.role} onChange={(e) => role.mutate({ id: m.id, role: e.target.value })}>
                        {ROLES.map(([k, label]) => (
                          <option key={k} value={k}>
                            {label}
                          </option>
                        ))}
                      </NativeSelect>
                      <Button size="icon" variant="ghost" aria-label={`Remove ${m.name}`} onClick={() => remove.mutate(m.id)}>
                        <Trash2 />
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Load>
      </Panel>
      <Panel title="Add someone">
        <form
          className="grid items-end gap-4 sm:grid-cols-[1fr_1fr_9rem_auto]"
          onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            add.mutate(Object.fromEntries(new FormData(form)), { onSuccess: () => form.reset() });
          }}
        >
          <Field label="Name" htmlFor="t-name">
            <Input id="t-name" name="name" maxLength={100} />
          </Field>
          <Field label="Email" htmlFor="t-email">
            <Input id="t-email" name="email" type="email" required />
          </Field>
          <Field label="Role" htmlFor="t-role">
            <NativeSelect id="t-role" name="role" defaultValue="sales">
              {ROLES.map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Button type="submit" disabled={add.isPending}>
            Add
          </Button>
        </form>
        <dl className="mt-5 grid gap-1.5 text-xs text-muted-foreground">
          {ROLES.map(([k, label, what]) => (
            <div key={k} className="flex gap-2">
              <dt className="w-16 font-medium text-foreground">{label}</dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
      </Panel>
      <Dialog open={!!password} onOpenChange={(o) => !o && setPassword(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Share this password privately</DialogTitle>
            <DialogDescription>We created an account for {password?.email}. This password is shown once.</DialogDescription>
          </DialogHeader>
          <div className="flex items-center justify-between gap-3 rounded-lg bg-muted px-3 py-2 font-mono text-sm">
            {password?.value}
            <CopyButton text={password?.value ?? ""} />
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

const LOGGED: Record<string, string> = {
  "team.added": "added a team member",
  "team.role": "changed a team member's role",
  "team.removed": "removed a team member",
  "profile.updated": "changed the business details",
  "profile.confirmed": "confirmed the business profile",
  "knowledge.saved": "saved an answer for the assistant",
  "knowledge.deleted": "deleted an answer for the assistant",
  "settings.updated": "changed settings",
  "automation.paused": "paused automation",
  "automation.resumed": "resumed automation",
  "integration.saved": "connected",
  "integration.removed": "disconnected",
  "suppression.added": "added someone to the do-not-contact list",
  "leads.exported": "exported customers",
  "leads.imported": "imported customers",
  "consent.recorded": "recorded a customer's consent choice",
  "lead.merged": "merged two customer records",
  "lead.deleted": "deleted a customer record",
  "agent.started": "gave the agent a goal:",
  "agent.cancelled": "stopped an agent run",
  "schedule.created": "scheduled an agent run",
  "campaign.created": "drafted a campaign",
  "campaign.edited": "edited a campaign",
  "campaign.status": "changed a campaign to",
  "page.created": "drafted a web page",
  "page.edited": "edited a web page",
  "approval.approved": "approved:",
  "approval.rejected": "turned down:",
  "approval.executed": "carried out:",
  "approval.failed": "could not complete:",
  "recommendation.accepted": "accepted a recommendation:",
};

function logged(action: string, d: Record<string, unknown>) {
  const subject = [d.title, d.objective, d.email, d.new, d.provider].find((x) => typeof x === "string" || typeof x === "number");
  const named = subject === undefined ? "" : action.startsWith("integration.") || action === "campaign.status" ? words(String(subject)) : String(subject);
  return [LOGGED[action] ?? words(action.replace(".", " ")).toLowerCase(), named].filter(Boolean).join(" ");
}

function Privacy({ s }: { s: Settings }) {
  const { can } = useApp();
  const list = useApi<{ id: string; channel: string; value: string; reason: string; created_at: string }[]>("/suppressions");
  const log = useApi<{ id: string; actor: string; action: string; detail: Record<string, unknown>; created_at: string }[]>(can("settings") ? "/audit?limit=100" : null);
  const save = useSave();
  const add = useAction((b: Record<string, FormDataEntryValue>) => api("/suppressions", { body: b }), { success: "They will not be contacted" });
  const [name, setName] = useState("");
  const remove = useAction(() => api(`/orgs/current?confirm=${encodeURIComponent(name)}`, { method: "DELETE" }), { only: [], onSuccess: () => window.location.assign("/") });
  return (
    <>
      <Panel title="Do not contact" note="Checked before every message, on every channel. Opt-outs are added automatically and cannot be removed here.">
        {can("leads") && (
          <form
            className="mb-5 flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              add.mutate(Object.fromEntries(new FormData(form)), { onSuccess: () => form.reset() });
            }}
          >
            <NativeSelect name="channel" aria-label="Channel" className="w-36">
              <option value="email">Email</option>
              <option value="whatsapp">WhatsApp</option>
              <option value="phone">Phone calls</option>
            </NativeSelect>
            <Input name="value" aria-label="Address or number" placeholder="Email address or phone number" required className="max-w-72" />
            <Button type="submit" variant="outline" disabled={add.isPending}>
              Add
            </Button>
          </form>
        )}
        {list.data?.length ? (
          <ul className="max-h-64 divide-y overflow-y-auto text-sm">
            {list.data.map((x) => (
              <li key={x.id} className="flex flex-wrap justify-between gap-x-4 py-2">
                <span className="break-all">{x.value}</span>
                <span className="text-muted-foreground">
                  {words(x.channel)}, {x.reason}, {day(x.created_at)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No one has opted out.</p>
        )}
      </Panel>
      {can("settings") && (
        <Panel title="How long to keep people who never became customers" note="After this many days without any activity, their record is erased. Won customers and open deals are kept.">
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate({ retention_days: Number(new FormData(e.currentTarget).get("days")) });
            }}
          >
            <Input name="days" aria-label="Days" type="number" min={30} max={3650} defaultValue={s.retention_days} className="w-28" />
            <Button type="submit" variant="outline" disabled={save.isPending}>
              Save
            </Button>
          </form>
        </Panel>
      )}
      {log.data && (
        <Panel title="Activity log" note="Who did what, including the agent.">
          <ul className="max-h-96 divide-y overflow-y-auto text-sm">
            {log.data.map((a) => (
              <li key={a.id} className="flex flex-wrap justify-between gap-x-4 py-2">
                <span>
                  <span className="font-medium">{a.actor === "system" ? "GrowthOS" : a.actor}</span> <span className="text-muted-foreground">{logged(a.action, a.detail)}</span>
                </span>
                <span className="text-xs leading-5 text-muted-foreground">{dayTime(a.created_at)}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {can("owner") && (
        <Panel title="Delete this business" note={`Permanently removes ${s.org.name} with all customers, campaigns and conversations. End live ads first: deleting does not stop them on Google or Meta.`}>
          <div className="flex flex-wrap gap-2">
            <Input aria-label="Type the business name to confirm" placeholder={`Type ${s.org.name}`} value={name} onChange={(e) => setName(e.target.value)} className="max-w-72" />
            <Button variant="destructive" disabled={name !== s.org.name || remove.isPending} onClick={() => remove.mutate()}>
              Delete permanently
            </Button>
          </div>
        </Panel>
      )}
    </>
  );
}
