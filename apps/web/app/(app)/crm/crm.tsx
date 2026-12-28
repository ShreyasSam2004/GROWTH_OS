"use client";

import { DndContext, KeyboardSensor, PointerSensor, useDraggable, useDroppable, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { ChevronLeft, ChevronRight, Columns3, Download, Plus, Search, TableProperties, X } from "lucide-react";
import { cn } from "cn";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Field, Load, NativeSelect, PageHead, Panel, Score, Tag } from "@/components/bits";
import { ImportCustomers } from "@/components/import-customers";
import { LostDialog } from "@/components/lost-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, useAction, useApi } from "@/lib/api";
import { STAGES, ago, inr, num, sourceName, type Stage, words } from "@/lib/format";
import type { Estimator, Lead } from "@/lib/types";

type Listing = { total: number; leads: Lead[]; stages: Partial<Record<Stage, { count: number; value: string }>> };
export type Options = { sources: string[]; localities: string[]; categories: { key: string; label: string; kind: string }[]; tags: string[]; stages: string[]; estimator: Estimator | null };
const FILTERS = ["search", "type", "stage", "intent", "source", "locality", "category", "tag", "campaign_id", "run_id", "min_score"] as const;
const SIZE = 50;

export function Crm() {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const { can } = useApp();
  const board = params.get("view") === "board";
  const page = Number(params.get("page") ?? 1);
  const active = FILTERS.filter((f) => params.get(f));

  const set = (change: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(change)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in change)) next.delete("page");
    router.replace(`${path}?${next}`, { scroll: false });
  };

  const q = new URLSearchParams();
  for (const f of active) if (!(board && f === "stage")) q.set(f, params.get(f)!);
  const filters = q.toString();
  q.set("sort", params.get("sort") ?? "score");
  q.set("size", String(board ? 200 : SIZE));
  if (!board) q.set("page", String(page));
  const list = useApi<Listing>(`/leads?${q}`);
  const options = useApi<Options>("/leads/options");

  return (
    <>
      <PageHead title="CRM" note="Everyone you could sell to and everyone who has asked. A score predicts fit. It is not a sign that they are interested.">
        {can("export") && (
          <Button variant="outline" nativeButton={false} render={<a href={`/api/leads/export?${filters}`} download />}>
            <Download aria-hidden />
            Export
          </Button>
        )}
        {can("leads") && (
          <>
            <ImportCustomers />
            <AddLead categories={options.data?.categories ?? []} />
          </>
        )}
      </PageHead>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <SearchBox value={params.get("search") ?? ""} onChange={(v) => set({ search: v })} />
        <Pick label="Type" value={params.get("type")} onChange={(v) => set({ type: v })} options={[["b2b", "Businesses"], ["b2c", "Individuals"]]} />
        {!board && <Pick label="Stage" value={params.get("stage")} onChange={(v) => set({ stage: v })} options={STAGES.map((s) => [s, words(s)])} />}
        <Pick label="Interest" value={params.get("intent")} onChange={(v) => set({ intent: v })} options={[["stated", "Said they are interested"], ["engaged", "Has responded"], ["none", "No sign yet"]]} />
        <Pick label="Area" value={params.get("locality")} onChange={(v) => set({ locality: v })} options={(options.data?.localities ?? []).map((l) => [l, l])} />
        <Pick label="Group" value={params.get("category")} onChange={(v) => set({ category: v })} options={(options.data?.categories ?? []).map((c) => [c.key, c.label])} />
        <Pick label="Source" value={params.get("source")} onChange={(v) => set({ source: v })} options={(options.data?.sources ?? []).map((s) => [s, sourceName(s)])} />
        {!!options.data?.tags.length && <Pick label="Tag" value={params.get("tag")} onChange={(v) => set({ tag: v })} options={options.data.tags.map((t) => [t, t])} />}
        {active.length > 0 && (
          <Button size="sm" variant="ghost" onClick={() => set(Object.fromEntries(FILTERS.map((f) => [f, null])))}>
            <X aria-hidden />
            Clear filters
          </Button>
        )}
        <div className="ml-auto flex rounded-lg border bg-card p-0.5" role="group" aria-label="View">
          <Button size="sm" variant={board ? "ghost" : "secondary"} aria-pressed={!board} onClick={() => set({ view: null })}>
            <TableProperties aria-hidden />
            Table
          </Button>
          <Button size="sm" variant={board ? "secondary" : "ghost"} aria-pressed={board} onClick={() => set({ view: "board", stage: null })}>
            <Columns3 aria-hidden />
            Board
          </Button>
        </div>
      </div>
      {params.get("run_id") && <p className="mb-3 text-sm text-muted-foreground">Showing prospects found by one agent run.</p>}
      {params.get("campaign_id") && <p className="mb-3 text-sm text-muted-foreground">Showing customers from one campaign.</p>}

      <Load query={list} rows={10}>
        {(d) =>
          d.total === 0 ? (
            <Panel>
              {active.length ? (
                <Empty title="No one matches these filters">Remove a filter to see more people.</Empty>
              ) : (
                <Empty
                  title="No customers yet"
                  action={
                    <Button nativeButton={false} render={<Link href="/agent" />}>
                      Ask the agent to find some
                    </Button>
                  }
                >
                  The agent can find businesses that match your ideal customer. You can also import a spreadsheet, or add someone by hand.
                </Empty>
              )}
            </Panel>
          ) : board ? (
            <Board data={d} />
          ) : (
            <LeadTable data={d} page={page} sort={params.get("sort") ?? "score"} setSort={(s) => set({ sort: s })} setPage={(p) => set({ page: String(p) })} />
          )
        }
      </Load>
    </>
  );
}

function SearchBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => {
    if (text === value) return;
    const t = setTimeout(() => onChange(text), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only typing should trigger a search
  }, [text]);
  return (
    <div className="relative w-full sm:w-64">
      <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
      <Input type="search" aria-label="Search customers" placeholder="Name, email, phone or area" className="pl-8" value={text} onChange={(e) => setText(e.target.value)} />
    </div>
  );
}

function Pick({ label, value, options, onChange }: { label: string; value: string | null; options: [string, string][]; onChange: (v: string | null) => void }) {
  return (
    <NativeSelect aria-label={label} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)} className={cn("w-auto max-w-44 max-sm:w-[calc(50%-0.25rem)] max-sm:max-w-none", value && "border-primary bg-accent")}>
      <option value="">{label}: any</option>
      {options.map(([k, v]) => (
        <option key={k} value={k}>
          {v}
        </option>
      ))}
    </NativeSelect>
  );
}

export function Intent({ value }: { value: Lead["intent"] }) {
  if (value === "stated") return <Tag tone="good">Interested</Tag>;
  if (value === "engaged") return <Tag>Responded</Tag>;
  return <span className="text-xs text-muted-foreground">No sign yet</span>;
}

function LeadTable({ data, page, sort, setSort, setPage }: { data: Listing; page: number; sort: string; setSort: (s: string) => void; setPage: (p: number) => void }) {
  const { now } = useApp();
  const pages = Math.ceil(data.total / SIZE);
  const head = (key: string, label: string, className?: string) => (
    <TableHead className={className} aria-sort={sort === key ? (key === "name" ? "ascending" : "descending") : undefined}>
      <button type="button" onClick={() => setSort(key)} className={cn("rounded outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50", sort === key && "font-semibold text-foreground")}>
        {label}
        {sort === key && <span aria-hidden> {key === "name" ? "↑" : "↓"}</span>}
      </button>
    </TableHead>
  );
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            {head("name", "Customer", "pl-5")}
            {head("score", "Score")}
            <TableHead className="hidden sm:table-cell">Interest</TableHead>
            <TableHead className="max-sm:pr-4">Stage</TableHead>
            <TableHead className="hidden xl:table-cell">Next step</TableHead>
            {head("value", "Value", "hidden text-right sm:table-cell")}
            {head("recent", "Updated", "hidden pr-5 text-right md:table-cell")}
          </TableRow>
        </TableHeader>
        <TableBody>
          {data.leads.map((l) => (
            <TableRow key={l.id}>
              <TableCell className="py-2.5 pl-5 whitespace-normal">
                <Link href={`/crm/${l.id}`} className="font-medium underline-offset-4 hover:underline">
                  {l.name}
                </Link>
                <span className="block text-xs text-muted-foreground">{[l.category && words(l.category), l.locality].filter(Boolean).join(", ") || (l.type === "b2b" ? "Business" : "Individual")}</span>
              </TableCell>
              <TableCell>
                <Score value={l.score} confidence={l.confidence} />
              </TableCell>
              <TableCell className="hidden sm:table-cell">
                <Intent value={l.intent} />
              </TableCell>
              <TableCell className="max-sm:pr-4">{words(l.stage)}</TableCell>
              <TableCell className="hidden max-w-64 truncate text-muted-foreground xl:table-cell">{l.next_action}</TableCell>
              <TableCell className="hidden text-right tabular-nums sm:table-cell">{Number(l.deal_value) ? inr(l.deal_value) : <span className="text-muted-foreground">Not set</span>}</TableCell>
              <TableCell className="hidden pr-5 text-right text-xs text-muted-foreground md:table-cell">{ago(l.updated_at, now)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <div className="flex items-center justify-between border-t px-5 py-2.5 text-sm text-muted-foreground">
        <span className="tabular-nums">
          {num((page - 1) * SIZE + 1)} to {num(Math.min(page * SIZE, data.total))} of {num(data.total)}
        </span>
        {pages > 1 && (
          <div className="flex gap-1">
            <Button size="icon-sm" variant="ghost" aria-label="Previous page" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              <ChevronLeft />
            </Button>
            <Button size="icon-sm" variant="ghost" aria-label="Next page" disabled={page >= pages} onClick={() => setPage(page + 1)}>
              <ChevronRight />
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}

function Board({ data }: { data: Listing }) {
  const { can } = useApp();
  const [moved, setMoved] = useState<Record<string, Stage>>({});
  const [losing, setLosing] = useState<Lead | null>(null);
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }), useSensor(KeyboardSensor));
  const move = useAction(({ lead, stage, reason }: { lead: Lead; stage: Stage; reason?: string }) => api(`/leads/${lead.id}`, { method: "PATCH", body: { stage, lost_reason: reason ?? "" } }), {
    success: (_, v) => `${v.lead.name} moved to ${words(v.stage)}`,
  });
  const run = (lead: Lead, stage: Stage, reason?: string) => {
    setMoved((m) => ({ ...m, [lead.id]: stage }));
    move.mutate({ lead, stage, reason }, { onError: () => setMoved((m) => ({ ...m, [lead.id]: lead.stage })) });
  };
  const end = (e: DragEndEvent) => {
    const lead = data.leads.find((l) => l.id === e.active.id);
    const stage = e.over?.id as Stage | undefined;
    if (!lead || !stage || stage === (moved[lead.id] ?? lead.stage)) return;
    if (stage === "lost") setLosing(lead);
    else run(lead, stage);
  };
  return (
    <>
      <DndContext id="crm-board" sensors={sensors} onDragEnd={end}>
        <div className="flex gap-3 overflow-x-auto pb-4">
          {STAGES.map((s) => (
            <Column key={s} stage={s} leads={data.leads.filter((l) => (moved[l.id] ?? l.stage) === s)} value={data.stages[s]?.value} draggable={can("leads")} />
          ))}
        </div>
      </DndContext>
      {data.total > data.leads.length && <p className="text-sm text-muted-foreground">Showing the top {num(data.leads.length)} of {num(data.total)}. Use filters to narrow the board.</p>}
      <LostDialog open={!!losing} close={() => setLosing(null)} confirm={(reason) => losing && (run(losing, "lost", reason), setLosing(null))} />
    </>
  );
}

function Column({ stage, leads, value, draggable }: { stage: Stage; leads: Lead[]; value?: string; draggable: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: stage });
  return (
    <section ref={setNodeRef} aria-label={words(stage)} className={cn("flex w-60 shrink-0 flex-col rounded-xl bg-secondary p-2", isOver && "ring-2 ring-ring")}>
      <div className="flex items-baseline justify-between px-1.5 pt-1 pb-2.5">
        <h2 className="font-sans text-sm font-semibold">
          {words(stage)} <span className="font-normal text-muted-foreground tabular-nums">{leads.length}</span>
        </h2>
        {Number(value) > 0 && <span className="text-xs text-muted-foreground tabular-nums">{inr(value, { compact: true })}</span>}
      </div>
      <div className="flex max-h-[65vh] min-h-24 flex-1 flex-col gap-2 overflow-y-auto">
        {leads.map((l) => (
          <Card key={l.id} lead={l} draggable={draggable} />
        ))}
      </div>
    </section>
  );
}

function Card({ lead, draggable }: { lead: Lead; draggable: boolean }) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({ id: lead.id, disabled: !draggable });
  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      aria-label={`${lead.name}, score ${lead.score}`}
      style={transform ? { transform: `translate(${transform.x}px, ${transform.y}px)` } : undefined}
      className={cn("rounded-lg border bg-card p-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50", draggable && "cursor-grab touch-manipulation", isDragging && "relative z-20 cursor-grabbing shadow-lg")}
    >
      <Link href={`/crm/${lead.id}`} className="font-medium underline-offset-4 hover:underline" draggable={false}>
        {lead.name}
      </Link>
      <p className="text-xs text-muted-foreground">{[lead.category && words(lead.category), lead.locality].filter(Boolean).join(", ")}</p>
      <div className="mt-2 flex items-center justify-between gap-2">
        <Score value={lead.score} className="text-xs" />
        {lead.intent === "stated" ? <Tag tone="good">Interested</Tag> : Number(lead.deal_value) > 0 && <span className="text-xs tabular-nums">{inr(lead.deal_value, { compact: true })}</span>}
      </div>
    </div>
  );
}

function AddLead({ categories }: { categories: Options["categories"] }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<"b2b" | "b2c">("b2c");
  const add = useAction((body: Record<string, unknown>) => api<{ id: string; created: boolean }>("/leads", { body }), {
    success: (r) => (r.created ? "Customer added" : "You already have this customer, so we opened their record"),
    onSuccess: (r) => router.push(`/crm/${r.id}`),
  });
  const text = (name: string, label: string, props = {}) => (
    <Field label={label} htmlFor={`add-${name}`}>
      <Input id={`add-${name}`} name={name} {...props} />
    </Field>
  );
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button />}>
        <Plus aria-hidden />
        Add customer
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Add a customer</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate({ ...Object.fromEntries(new FormData(e.currentTarget)), type });
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Type" htmlFor="add-type">
              <NativeSelect id="add-type" value={type} onChange={(e) => setType(e.target.value as "b2b")}>
                <option value="b2c">Individual</option>
                <option value="b2b">Business</option>
              </NativeSelect>
            </Field>
            <Field label="Group" htmlFor="add-category">
              <NativeSelect id="add-category" name="category" defaultValue="">
                <option value="">Not sure</option>
                {categories
                  .filter((c) => c.kind === type)
                  .map((c) => (
                    <option key={c.key} value={c.key}>
                      {c.label}
                    </option>
                  ))}
              </NativeSelect>
            </Field>
            {text("name", "Name", { required: true, minLength: 2, maxLength: 200 })}
            {text("phone", "Phone", { type: "tel" })}
            {text("email", "Email", { type: "email" })}
            {type === "b2b" && text("website", "Website")}
            {text("locality", "Area")}
            {text("city", "City")}
          </div>
          <DialogFooter>
            <Button type="submit" disabled={add.isPending}>
              Add customer
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
