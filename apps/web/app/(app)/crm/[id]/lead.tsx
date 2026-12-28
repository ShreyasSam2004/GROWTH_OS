"use client";

import { ArrowLeft, Ban, Calculator, ExternalLink, Mail, MessageSquare, MoreHorizontal, Pencil, ShieldCheck, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Field, Load, NativeSelect, Panel, Status, Tag } from "@/components/bits";
import { BookVisit } from "@/components/booking";
import { EstimateView, EstimatorFields } from "@/components/estimator";
import { LostDialog } from "@/components/lost-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, newKey, useAction, useApi } from "@/lib/api";
import { STAGES, ago, channelName, day, dayTime, inr, sourceName, type Stage, words } from "@/lib/format";
import type { EstimateResult, Lead, LeadDetail } from "@/lib/types";

import { Intent, type Options } from "../crm";

export function LeadView({ id }: { id: string }) {
  const q = useApi<LeadDetail>(`/leads/${id}`);
  return (
    <>
      <Link href="/crm" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground underline-offset-4 hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden />
        CRM
      </Link>
      <Load query={q} rows={9}>
        {(l) => <Detail l={l} />}
      </Load>
    </>
  );
}

function usePatch(l: LeadDetail, success?: string, onSuccess?: () => void) {
  return useAction((body: Record<string, unknown>) => api(`/leads/${l.id}`, { method: "PATCH", body }), { success, onSuccess });
}

function Detail({ l }: { l: LeadDetail }) {
  const { can, now, settings } = useApp();
  const edit = can("leads");
  const options = useApi<Options>("/leads/options");
  const group = options.data?.categories.find((c) => c.key === l.category)?.label ?? (l.category && words(l.category));
  return (
    <>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-[1.65rem] leading-tight font-semibold tracking-[-0.02em]">{l.name}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{[l.type === "b2b" ? "Business" : "Individual", group, [l.locality, l.city].filter(Boolean).join(", ")].filter(Boolean).join(" · ")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {edit && <StagePicker l={l} />}
          {edit && <BookVisit leadId={l.id} name={l.name} />}
          {can("conversations") && <Compose l={l} />}
          <More l={l} />
        </div>
      </header>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_21rem]">
        <div className="min-w-0 space-y-5">
          <Panel>
            <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-4">
              <div className="flex-1 basis-80">
                <p className="text-xs text-muted-foreground">Next step</p>
                <p className="mt-0.5 font-heading text-lg font-semibold">{l.next_action || "No action needed"}</p>
                {l.channel && l.channel !== "none" && <p className="text-sm text-muted-foreground">Best approach: {l.channel === "phone" ? "a phone call" : channelName(l.channel)}</p>}
                <p className="mt-3 max-w-[65ch] text-sm">{l.explanation}</p>
              </div>
              <dl className="grid grid-cols-3 gap-6 text-sm">
                <div>
                  <dt className="text-xs text-muted-foreground">Fit score</dt>
                  <dd className="mt-0.5 font-heading text-2xl font-semibold tabular-nums">{l.score}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Data known</dt>
                  <dd className="mt-0.5 font-heading text-2xl font-semibold tabular-nums">{l.confidence}%</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Interest</dt>
                  <dd className="mt-1.5">
                    <Intent value={l.intent} />
                  </dd>
                </div>
              </dl>
            </div>
            {l.intent !== "stated" && l.score_detail.intent_note && <p className="mt-4 border-t pt-3 text-xs text-muted-foreground">{l.score_detail.intent_note}</p>}
          </Panel>

          <div className="grid gap-5 xl:grid-cols-2">
            <Panel title="Why this score">
              <ul className="space-y-3 text-sm">
                {l.score_detail.factors?.map((f) => (
                  <li key={f.key}>
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="font-medium">{f.label}</span>
                      <span className="text-xs text-muted-foreground tabular-nums">{f.value === null ? "Not known" : `${Math.round(f.value * f.weight)} of ${f.weight}`}</span>
                    </div>
                    <div className="mt-1 h-1 rounded-full bg-muted" aria-hidden>
                      <div className="h-full rounded-full bg-primary" style={{ width: `${(f.value ?? 0) * 100}%` }} />
                    </div>
                    {f.reason && <p className="mt-1 text-xs text-muted-foreground">{f.reason}</p>}
                  </li>
                ))}
              </ul>
              {l.missing.length > 0 && (
                <div className="mt-4 rounded-lg bg-attention-soft px-3 py-2.5 text-sm text-attention">
                  <p className="font-medium">Still unknown</p>
                  <p>{l.missing.join(", ")}</p>
                </div>
              )}
            </Panel>
            <Panel title="Evidence" note="Where each fact came from and when.">
              {l.evidence.length ? (
                <ul className="space-y-3 text-sm">
                  {l.evidence.map((e) => (
                    <li key={e.id}>
                      <p>{e.claim}</p>
                      <p className="text-xs text-muted-foreground">
                        {e.source_url ? (
                          <a href={e.source_url} target="_blank" rel="noreferrer nofollow" className="underline underline-offset-2">
                            {sourceName(e.source)}
                            <ExternalLink className="ml-0.5 inline size-3" aria-hidden />
                          </a>
                        ) : (
                          sourceName(e.source)
                        )}
                        , {e.verification}, {day(e.retrieved_at)}. {e.confidence}% confidence.
                      </p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted-foreground">Nothing has been checked against an outside source yet.</p>
              )}
            </Panel>
          </div>

          {edit && options.data?.estimator && <EstimatePanel l={l} options={options.data} />}

          <Panel title="History">
            {edit && <AddNote id={l.id} />}
            <ol className="mt-5 space-y-4">
              {l.history.map((a) => (
                <li key={a.id} className="flex justify-between gap-4 text-sm">
                  <div className="min-w-0">
                    <p className="font-medium">{a.title}</p>
                    {a.body && <p className="mt-0.5 max-w-[65ch] whitespace-pre-line text-muted-foreground">{a.body}</p>}
                    <p className="text-xs text-muted-foreground">{{ ai: "AI assistant", system: "GrowthOS", human: "Your team", customer: "Customer" }[a.actor] ?? a.actor}</p>
                  </div>
                  <time className="shrink-0 text-xs leading-5 text-muted-foreground" dateTime={a.at}>
                    {ago(a.at, now)}
                  </time>
                </li>
              ))}
            </ol>
          </Panel>
        </div>

        <div className="space-y-5">
          <DetailsPanel l={l} edit={edit} options={options.data} />
          {l.contacts.length > 0 && (
            <Panel title="People">
              <ul className="space-y-3 text-sm">
                {l.contacts.map((c) => (
                  <li key={c.id}>
                    <p className="font-medium">{c.name || c.role}</p>
                    {c.name && <p className="text-xs text-muted-foreground">{c.role}</p>}
                    {c.email && (
                      <p className="mt-0.5 flex flex-wrap items-center gap-1.5 break-all">
                        {c.email}
                        <EmailStatus value={c.email_status} />
                      </p>
                    )}
                    {c.phone && <p>{c.phone}</p>}
                    <p className="text-xs text-muted-foreground">
                      {sourceName(c.source)}, {day(c.retrieved_at)}
                    </p>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
          <Permission l={l} edit={edit} />
          {l.conversations.length > 0 && (
            <Panel title="Conversations">
              <ul className="space-y-2 text-sm">
                {l.conversations.map((c) => (
                  <li key={c.id} className="flex justify-between gap-3">
                    <Link href={`/conversations?id=${c.id}`} className="font-medium underline-offset-4 hover:underline">
                      {c.subject || channelName(c.channel)}
                    </Link>
                    <span className="shrink-0 text-xs text-muted-foreground">{ago(c.last_message_at, now)}</span>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
          {l.appointments.length > 0 && (
            <Panel title={settings.org.industry === "solar" ? "Site visits" : "Appointments"}>
              <ul className="space-y-3 text-sm">
                {l.appointments.map((a) => (
                  <Visit key={a.id} a={a} edit={edit} />
                ))}
              </ul>
            </Panel>
          )}
          {l.follow_ups.length > 0 && (
            <Panel title="Follow-ups">
              <ul className="space-y-2.5 text-sm">
                {l.follow_ups.map((f) => (
                  <li key={f.id}>
                    <div className="flex justify-between gap-3">
                      <span>
                        {channelName(f.channel)}, {day(f.due_at)}
                      </span>
                      <Status value={f.status} />
                    </div>
                    {f.reason && <p className="text-xs text-muted-foreground">{f.reason}</p>}
                  </li>
                ))}
              </ul>
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}

function EmailStatus({ value }: { value: string }) {
  if (value === "valid") return <Tag tone="good">Verified</Tag>;
  if (value === "invalid") return <Tag tone="bad">Does not work</Tag>;
  return <Tag>Not verified</Tag>;
}

function StagePicker({ l }: { l: LeadDetail }) {
  const [losing, setLosing] = useState(false);
  const patch = usePatch(l, "Stage updated", () => setLosing(false));
  return (
    <>
      <NativeSelect aria-label="Stage" className="w-40 font-medium" value={l.stage} disabled={patch.isPending} onChange={(e) => (e.target.value === "lost" ? setLosing(true) : patch.mutate({ stage: e.target.value }))}>
        {STAGES.map((s: Stage) => (
          <option key={s} value={s}>
            {words(s)}
          </option>
        ))}
      </NativeSelect>
      <LostDialog open={losing} close={() => setLosing(false)} confirm={(lost_reason) => patch.mutate({ stage: "lost", lost_reason })} />
    </>
  );
}

function DetailsPanel({ l, edit, options }: { l: LeadDetail; edit: boolean; options?: Options }) {
  const [editing, setEditing] = useState(false);
  const team = useApi<{ user_id: string; name: string }[]>("/team");
  const patch = usePatch(l, "Saved", () => setEditing(false));
  const rows: [string, React.ReactNode][] = [
    ["Email", l.email && <span className="flex flex-wrap items-center justify-end gap-1.5 break-all">{l.email} <EmailStatus value={l.email_status} /></span>],
    ["Phone", l.phone],
    ["Website", l.website && <a href={l.website} target="_blank" rel="noreferrer nofollow" className="break-all underline underline-offset-2">{l.website.replace(/^https?:\/\//, "")}</a>],
    ["Address", l.address],
    ["Deal value", Number(l.deal_value) ? inr(l.deal_value) : null],
    ["Wants it", l.timeline],
    ["Owner", team.data?.find((t) => t.user_id === l.owner_id)?.name],
    ["Came from", l.campaign ? <Link href={`/campaigns/${l.campaign.id}`} className="underline underline-offset-2">{l.campaign.name}</Link> : sourceName(l.source)],
    ["Tags", l.tags.join(", ")],
    ["Lost because", l.lost_reason],
    ...Object.entries(l.attributes).filter(([k]) => !["roof_source", "referred_by"].includes(k)).map(([k, v]): [string, React.ReactNode] => [ATTR[k] ?? words(k), typeof v === "number" ? v.toLocaleString("en-IN") : words(String(v))]),
  ];
  return (
    <Panel
      title="Details"
      action={
        edit && (
          <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
            <Pencil aria-hidden />
            Edit
          </Button>
        )
      }
    >
      <dl className="space-y-2.5 text-sm">
        {rows
          .filter(([, v]) => v)
          .map(([k, v]) => (
            <div key={k} className="flex justify-between gap-4">
              <dt className="shrink-0 text-muted-foreground">{k}</dt>
              <dd className="text-right">{v}</dd>
            </div>
          ))}
      </dl>
      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Edit details</DialogTitle>
          </DialogHeader>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
              patch.mutate({ ...f, email: f.email || null, phone: f.phone || null, website: f.website || null, owner_id: f.owner_id || null, deal_value: f.deal_value || 0, tags: f.tags.split(",").map((t) => t.trim()).filter(Boolean) });
            }}
          >
            <div className="grid gap-4 sm:grid-cols-2">
              {(
                [
                  ["name", "Name", l.name, { required: true, minLength: 2 }],
                  ["phone", "Phone", l.phone, { type: "tel" }],
                  ["email", "Email", l.email, { type: "email" }],
                  ["website", "Website", l.website, {}],
                  ["locality", "Area", l.locality, {}],
                  ["city", "City", l.city, {}],
                  ["deal_value", "Deal value (₹)", Number(l.deal_value), { type: "number", min: 0 }],
                  ["timeline", "When do they want it?", l.timeline, {}],
                ] as [string, string, string | number | null, object][]
              ).map(([k, label, v, props]) => (
                <Field key={k} label={label} htmlFor={`e-${k}`}>
                  <Input id={`e-${k}`} name={k} defaultValue={v ?? ""} {...props} />
                </Field>
              ))}
              <Field label="Group" htmlFor="e-category">
                <NativeSelect id="e-category" name="category" defaultValue={l.category}>
                  <option value="">Not set</option>
                  {options?.categories
                    .filter((c) => c.kind === l.type || c.key === l.category)
                    .map((c) => (
                      <option key={c.key} value={c.key}>
                        {c.label}
                      </option>
                    ))}
                </NativeSelect>
              </Field>
              <Field label="Owner" htmlFor="e-owner">
                <NativeSelect id="e-owner" name="owner_id" defaultValue={l.owner_id ?? ""}>
                  <option value="">No one</option>
                  {team.data?.map((t) => (
                    <option key={t.user_id} value={t.user_id}>
                      {t.name}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
            </div>
            <Field label="Tags" htmlFor="e-tags" hint="Separate with commas">
              <Input id="e-tags" name="tags" defaultValue={l.tags.join(", ")} />
            </Field>
            <DialogFooter>
              <Button type="submit" disabled={patch.isPending}>
                Save
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </Panel>
  );
}

const ATTR: Record<string, string> = { roof_m2: "Roof area (m²)", solar_kw: "Solar potential (kW)", monthly_bill: "Monthly bill (₹)", roof_area_sqft: "Roof area (sq ft)", property_type: "Property", roof_coverage: "Rooftop data" };

function EstimatePanel({ l, options }: { l: LeadDetail; options: Options }) {
  const [open, setOpen] = useState(false);
  const run = useAction((inputs: Record<string, FormDataEntryValue>) => api<EstimateResult>(`/leads/${l.id}/estimate`, { body: { inputs } }), { success: "Estimate saved to their record" });
  const uncovered = l.attributes.roof_coverage === "unavailable";
  return (
    <Panel
      title="Estimate"
      note={uncovered ? "Rooftop data does not cover this address. Ask for the roof size and work it out here." : "Worked out only from figures the customer gives you."}
      action={
        !open && (
          <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
            <Calculator aria-hidden />
            Work out
          </Button>
        )
      }
    >
      {l.estimate && !run.data && (
        <p className="text-sm">
          Last estimate: <span className="font-medium tabular-nums">{l.estimate.kw} kW</span>
          {l.estimate.yearly_saving ? `, saving about ${inr(l.estimate.yearly_saving)} a year` : ""}
          {l.estimate.payback_years ? `, paid back in about ${l.estimate.payback_years} years` : ""}.
        </p>
      )}
      {open && (
        <form
          className="mt-3 grid gap-4 sm:grid-cols-3"
          onSubmit={(e) => {
            e.preventDefault();
            run.mutate(Object.fromEntries(new FormData(e.currentTarget)));
          }}
        >
          <EstimatorFields estimator={{ ...options.estimator!, fields: options.estimator!.fields.map((f) => ({ ...f, default: null })) }} defaults={{ property_type: l.type === "b2b" ? "business" : "home", ...l.attributes }} />
          <Button type="submit" className="w-fit" disabled={run.isPending}>
            Work out estimate
          </Button>
        </form>
      )}
      {run.data && (
        <div className="mt-5 border-t pt-5">
          <EstimateView r={run.data} />
        </div>
      )}
    </Panel>
  );
}

function AddNote({ id }: { id: string }) {
  const [text, setText] = useState("");
  const [kind, setKind] = useState("note");
  const add = useAction(() => api(`/leads/${id}/notes`, { body: { kind, text } }), { success: "Added", onSuccess: () => setText("") });
  return (
    <form
      className="grid gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <Textarea aria-label="Note" placeholder={kind === "stated" ? "What did they tell you? For example: wants a visit next week, bill is around ₹8,000" : "Write a note"} value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} rows={2} />
      <div className="flex flex-wrap gap-2">
        <NativeSelect aria-label="Kind of note" value={kind} onChange={(e) => setKind(e.target.value)} className="h-8 w-auto">
          <option value="note">Note</option>
          <option value="call">Phone call</option>
          <option value="stated">They told us they are interested</option>
        </NativeSelect>
        <Button size="sm" type="submit" disabled={!text.trim() || add.isPending}>
          Add
        </Button>
      </div>
    </form>
  );
}

function Permission({ l, edit }: { l: LeadDetail; edit: boolean }) {
  const [editing, setEditing] = useState<{ channel: string; granted: boolean } | null>(null);
  const [source, setSource] = useState("");
  const save = useAction(() => api(`/leads/${l.id}/consent`, { body: { ...editing, source } }), { success: "Recorded", onSuccess: () => (setEditing(null), setSource("")) });
  const channels = [l.email && "email", l.phone && "whatsapp", l.phone && "phone"].filter(Boolean) as string[];
  return (
    <Panel title="Permission to contact">
      {!channels.length && <p className="text-sm text-muted-foreground">No contact details yet.</p>}
      <ul className="space-y-3 text-sm">
        {channels.map((c) => {
          const stop = l.suppressed.find((s) => s.channel === c);
          const ok = l.consents.find((k) => k.channel === c && k.status === "granted");
          return (
            <li key={c} className="flex items-start justify-between gap-3">
              <div>
                <p className="flex items-center gap-1.5 font-medium">
                  {stop ? <Ban className="size-3.5 text-destructive" aria-hidden /> : ok ? <ShieldCheck className="size-3.5 text-primary" aria-hidden /> : null}
                  {c === "phone" ? "Phone calls" : c === "email" ? "Email" : "WhatsApp"}
                </p>
                <p className="text-xs text-muted-foreground">
                  {stop ? `Do not contact: ${stop.reason}` : ok ? `Agreed ${day(ok.at)}: ${sourceName(ok.source)}` : c === "email" && l.type === "b2b" ? "Business introduction allowed, with an unsubscribe link" : "No permission recorded"}
                </p>
              </div>
              {edit && !stop && (
                <Button size="sm" variant="ghost" onClick={() => setEditing({ channel: c, granted: !ok })}>
                  {ok ? "Stop" : "Record"}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editing?.granted ? "Record permission" : "Stop contacting them"}</DialogTitle>
            <DialogDescription>{editing?.granted ? "Only record this if they really agreed. Say how and when." : "Adds them to the do-not-contact list for this channel. This cannot be undone from here."}</DialogDescription>
          </DialogHeader>
          <Input aria-label="How do you know?" placeholder={editing?.granted ? "Agreed on a call on 12 March" : "Asked us to stop by phone"} value={source} onChange={(e) => setSource(e.target.value)} maxLength={200} />
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
            <Button variant={editing?.granted ? "default" : "destructive"} disabled={source.trim().length < 3 || save.isPending} onClick={() => save.mutate()}>
              {editing?.granted ? "Record permission" : "Stop contacting"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Panel>
  );
}

function Visit({ a, edit }: { a: LeadDetail["appointments"][number]; edit: boolean }) {
  const { now } = useApp();
  const set = useAction((status: string) => api(`/appointments/${a.id}`, { method: "PATCH", body: { status } }), { success: "Updated" });
  const past = new Date(a.starts_at) < new Date(now);
  return (
    <li>
      <div className="flex justify-between gap-3">
        <span className="font-medium">{dayTime(a.starts_at)}</span>
        <Status value={a.status} />
      </div>
      {a.calendar_status === "failed" && <p className="text-xs text-attention">Not in your Google Calendar yet. We will keep trying.</p>}
      {edit && a.status === "booked" && (
        <div className="mt-1.5 flex gap-1">
          {past && (
            <>
              <Button size="sm" variant="outline" onClick={() => set.mutate("completed")}>
                Done
              </Button>
              <Button size="sm" variant="ghost" onClick={() => set.mutate("no_show")}>
                Did not attend
              </Button>
            </>
          )}
          <Button size="sm" variant="ghost" onClick={() => set.mutate("cancelled")}>
            Cancel
          </Button>
        </div>
      )}
    </li>
  );
}

function Compose({ l }: { l: LeadDetail }) {
  const [open, setOpen] = useState(false);
  const [channel, setChannel] = useState(l.email ? "email" : "whatsapp");
  const [key, setKey] = useState(newKey);
  const { demo } = useApp();
  const send = useAction((f: Record<string, FormDataEntryValue>) => api<{ status: string }>(`/leads/${l.id}/message`, { body: { ...f, channel, key } }), {
    success: (r) => (r.status === "queued" ? "Queued. It goes out when today's sending limit resets." : demo ? "Sent to the simulator" : "Sent"),
    onSuccess: () => (setOpen(false), setKey(newKey())),
  });
  if (!l.email && !l.phone) return null;
  return (
    <>
      <Button onClick={() => setOpen(true)}>
        <Mail aria-hidden />
        Message
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Message {l.name}</DialogTitle>
            <DialogDescription>Sent now, by you. It is refused if they have opted out or the channel needs permission you do not have.</DialogDescription>
          </DialogHeader>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              send.mutate(Object.fromEntries(new FormData(e.currentTarget)));
            }}
          >
            <Field label="Send by" htmlFor="m-channel">
              <NativeSelect id="m-channel" value={channel} onChange={(e) => setChannel(e.target.value)}>
                {l.email && <option value="email">Email to {l.email}</option>}
                {l.phone && <option value="whatsapp">WhatsApp to {l.phone}</option>}
              </NativeSelect>
            </Field>
            {channel === "email" && (
              <Field label="Subject" htmlFor="m-subject">
                <Input id="m-subject" name="subject" required maxLength={200} />
              </Field>
            )}
            <Field label="Message" htmlFor="m-text">
              <Textarea id="m-text" name="text" required rows={6} maxLength={5000} />
            </Field>
            <DialogFooter>
              <Button type="submit" disabled={send.isPending}>
                <MessageSquare aria-hidden />
                {send.isPending ? "Sending…" : "Send"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

function More({ l }: { l: LeadDetail }) {
  const { can } = useApp();
  const router = useRouter();
  const [mode, setMode] = useState<"merge" | "delete" | null>(null);
  const [search, setSearch] = useState("");
  const found = useApi<{ leads: Lead[] }>(mode === "merge" && search.length > 1 ? `/leads?type=${l.type}&size=8&search=${encodeURIComponent(search)}` : null);
  const merge = useAction((other_id: string) => api(`/leads/${l.id}/merge`, { body: { other_id } }), { success: "Records merged", onSuccess: () => setMode(null) });
  const remove = useAction(() => api(`/leads/${l.id}`, { method: "DELETE" }), { success: "Record erased", onSuccess: () => router.replace("/crm"), only: [["/leads/options"]] });
  if (!can("leads")) return null;
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="outline" size="icon" aria-label="More actions" />}>
          <MoreHorizontal />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-44">
          <DropdownMenuItem onClick={() => setMode("merge")}>Merge a duplicate</DropdownMenuItem>
          {can("export") && (
            <DropdownMenuItem variant="destructive" onClick={() => setMode("delete")}>
              <Trash2 aria-hidden />
              Erase this person
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={mode === "merge"} onOpenChange={(o) => !o && setMode(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Merge a duplicate into {l.name}</DialogTitle>
            <DialogDescription>Messages, evidence and visits move here. The other record is removed.</DialogDescription>
          </DialogHeader>
          <Input autoFocus aria-label="Find the duplicate" placeholder="Search by name, email or phone" value={search} onChange={(e) => setSearch(e.target.value)} />
          <ul className="divide-y">
            {found.data?.leads
              .filter((x) => x.id !== l.id)
              .map((x) => (
                <li key={x.id} className="flex items-center justify-between gap-3 py-2">
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{x.name}</span>
                    <span className="block truncate text-xs text-muted-foreground">{[x.email, x.phone, x.locality].filter(Boolean).join(", ")}</span>
                  </span>
                  <Button size="sm" variant="outline" disabled={merge.isPending} onClick={() => merge.mutate(x.id)}>
                    Merge
                  </Button>
                </li>
              ))}
          </ul>
          {found.data && !found.data.leads.some((x) => x.id !== l.id) && <Empty title="No one else found" />}
        </DialogContent>
      </Dialog>
      <Dialog open={mode === "delete"} onOpenChange={(o) => !o && setMode(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Erase {l.name}?</DialogTitle>
            <DialogDescription>Their details, messages and visits are permanently deleted. Their address stays on the do-not-contact list so they are not approached again by accident.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Keep</DialogClose>
            <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate()}>
              Erase permanently
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
