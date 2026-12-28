"use client";

import { ArrowLeft, Bot, CalendarDays, CheckCheck, Mail, MessageCircle, MessageSquare, Search, Send, Sparkles, UserRound } from "lucide-react";
import { cn } from "cn";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Load, NativeSelect, PageHead, Panel, Status, Tag } from "@/components/bits";
import { BookVisit } from "@/components/booking";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, newKey, useAction, useApi } from "@/lib/api";
import { ago, channelName, clock, day, dayTime, words } from "@/lib/format";
import type { Appointment, Lead } from "@/lib/types";

type Row = { id: string; channel: string; status: "ai" | "human" | "closed"; language: string; unread: number; subject: string; last_message_at: string; lead_id: string | null; name: string; preview: string; last_sender: string | null };
type Msg = { id: string; direction: "in" | "out"; sender: string; body: string; subject: string; status: string; error: string; at: string; simulated: boolean };
type Thread = Omit<Row, "preview" | "last_sender" | "name"> & { last_inbound_at: string | null; lead: Lead | null; messages: Msg[]; draft: Msg | null };

const ICON = { web: MessageSquare, whatsapp: MessageCircle, email: Mail } as Record<string, typeof Mail>;

export function Conversations() {
  const params = useSearchParams();
  const router = useRouter();
  const id = params.get("id");
  const tab = params.get("tab") === "visits" ? "visits" : "inbox";
  return (
    <>
      <PageHead title="Conversations" note="Website chat, WhatsApp and email replies in one place. The assistant answers first and hands over when a person is needed.">
        <div className="flex rounded-lg border bg-card p-0.5" role="group" aria-label="View">
          <Button size="sm" variant={tab === "inbox" ? "secondary" : "ghost"} aria-pressed={tab === "inbox"} onClick={() => router.replace("/conversations")}>
            <MessageSquare aria-hidden />
            Messages
          </Button>
          <Button size="sm" variant={tab === "visits" ? "secondary" : "ghost"} aria-pressed={tab === "visits"} onClick={() => router.replace("/conversations?tab=visits")}>
            <CalendarDays aria-hidden />
            Visits
          </Button>
        </div>
      </PageHead>
      {tab === "visits" ? <Visits /> : <Inbox id={id} open={(x) => router.replace(x ? `/conversations?id=${x}` : "/conversations", { scroll: false })} />}
    </>
  );
}

function Inbox({ id, open }: { id: string | null; open: (id: string | null) => void }) {
  const [channel, setChannel] = useState("");
  const [state, setState] = useState("all");
  const [search, setSearch] = useState("");
  const list = useApi<Row[]>(`/conversations?channel=${channel}&state=${state}&search=${encodeURIComponent(search)}`, { refetchInterval: 8000 });
  const { now } = useApp();
  return (
    <div className="grid overflow-hidden rounded-xl border bg-card lg:h-[calc(100dvh-14rem)] lg:min-h-[34rem] lg:grid-cols-[21rem_minmax(0,1fr)]">
      <div className={cn("flex min-h-0 flex-col lg:border-r", id && "max-lg:hidden")}>
        <div className="grid gap-2 border-b p-3">
          <div className="relative">
            <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
            <Input type="search" aria-label="Search by name" placeholder="Search by name" className="pl-8" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <NativeSelect aria-label="Status" value={state} onChange={(e) => setState(e.target.value)} className="h-8 text-xs">
              <option value="all">All</option>
              <option value="waiting">Waiting for a person</option>
              <option value="ai">Assistant is answering</option>
              <option value="human">A person is answering</option>
            </NativeSelect>
            <NativeSelect aria-label="Channel" value={channel} onChange={(e) => setChannel(e.target.value)} className="h-8 text-xs">
              <option value="">Every channel</option>
              <option value="web">Website chat</option>
              <option value="whatsapp">WhatsApp</option>
              <option value="email">Email</option>
            </NativeSelect>
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto max-lg:max-h-[70vh]">
          <Load query={list} rows={6}>
            {(rows) =>
              rows.length ? (
                <ul className="divide-y">
                  {rows.map((c) => {
                    const Icon = ICON[c.channel] ?? MessageSquare;
                    return (
                      <li key={c.id}>
                        <button type="button" aria-current={c.id === id || undefined} onClick={() => open(c.id)} className={cn("block w-full px-4 py-3 text-left text-sm outline-none hover:bg-muted focus-visible:bg-muted", c.id === id && "bg-accent hover:bg-accent")}>
                          <span className="flex items-center gap-2">
                            <Icon className="size-3.5 shrink-0 text-muted-foreground" aria-label={channelName(c.channel)} />
                            <span className={cn("min-w-0 flex-1 truncate", c.unread ? "font-semibold" : "font-medium")}>{c.name}</span>
                            <span className="shrink-0 text-xs text-muted-foreground">{ago(c.last_message_at, now)}</span>
                          </span>
                          <span lang={c.language} className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">
                            {c.preview}
                          </span>
                          {c.unread > 0 && (
                            <Tag tone="wait" className="mt-1.5">
                              Waiting for a person
                            </Tag>
                          )}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <div className="px-4">
                  <Empty title={state !== "all" || channel || search ? "Nothing matches" : "No conversations yet"}>{state !== "all" || channel || search ? "Change the filters to see more." : "They start when someone replies to an email, writes on WhatsApp or uses the chat on your website."}</Empty>
                </div>
              )
            }
          </Load>
        </div>
      </div>
      <div className={cn("min-h-0 min-w-0", !id && "max-lg:hidden")}>
        {id ? (
          <ThreadView key={id} id={id} back={() => open(null)} />
        ) : (
          <div className="grid h-full place-items-center p-8 text-sm text-muted-foreground">Choose a conversation to read it.</div>
        )}
      </div>
    </div>
  );
}

function ThreadView({ id, back }: { id: string; back: () => void }) {
  const q = useApi<Thread>(`/conversations/${id}`, { refetchInterval: 5000 });
  const { can } = useApp();
  const read = useAction(() => api(`/conversations/${id}/read`, { method: "POST" }), { quiet: true, only: [["/counts"]] });
  const unread = q.data?.unread ?? 0;
  const { mutate } = read;
  const talk = can("conversations");
  useEffect(() => {
    if (unread > 0 && talk) mutate();
  }, [unread, talk, mutate]);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <Load query={q} rows={5}>
        {(t) => <Thread t={t} back={back} />}
      </Load>
    </div>
  );
}

const WHO: Record<string, string> = { ai: "Assistant", human: "Your team", customer: "Customer" };

function Thread({ t, back }: { t: Thread; back: () => void }) {
  const { can } = useApp();
  const end = useRef<HTMLDivElement>(null);
  const count = t.messages.length;
  useEffect(() => {
    const box = end.current?.parentElement; // scroll the messages, never the page
    if (box) box.scrollTop = box.scrollHeight;
  }, [count]);
  const mode = useAction((status: string) => api(`/conversations/${t.id}/status`, { body: { status } }), { success: (_, s) => ({ ai: "The assistant is answering again", human: "You have taken over", closed: "Closed" })[s] });
  const talk = can("conversations");
  const chat = t.channel !== "email";
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-3">
        <div className="flex min-w-0 items-center gap-2">
          <Button size="icon-sm" variant="ghost" className="lg:hidden" aria-label="Back to the list" onClick={back}>
            <ArrowLeft />
          </Button>
          <div className="min-w-0">
            <h2 className="truncate font-sans text-sm font-semibold">
              {t.lead ? (
                <Link href={`/crm/${t.lead.id}`} className="underline-offset-4 hover:underline">
                  {t.lead.name}
                </Link>
              ) : (
                "Website visitor"
              )}
            </h2>
            <p className="truncate text-xs text-muted-foreground">
              {channelName(t.channel)}
              {t.lead && `, ${words(t.lead.stage).toLowerCase()}, score ${t.lead.score}`}
              {t.subject && `. ${t.subject}`}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {chat && t.status !== "closed" && (
            <Tag icon={t.status === "ai" ? Bot : UserRound} tone={t.status === "ai" ? "plain" : "good"}>
              {t.status === "ai" ? "Assistant is answering" : "You are answering"}
            </Tag>
          )}
          {t.status === "closed" && <Tag>Closed</Tag>}
          {talk && t.lead && <BookVisit leadId={t.lead.id} name={t.lead.name} />}
          {talk && chat && t.status === "ai" && (
            <Button size="sm" variant="outline" onClick={() => mode.mutate("human")}>
              Take over
            </Button>
          )}
          {talk && chat && t.status !== "ai" && (
            <Button size="sm" variant="outline" onClick={() => mode.mutate("ai")}>
              Hand back to assistant
            </Button>
          )}
          {talk && t.status !== "closed" && (
            <Button size="sm" variant="ghost" onClick={() => mode.mutate("closed")}>
              Close
            </Button>
          )}
        </div>
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto bg-background px-5 py-5 max-lg:max-h-[55vh]" tabIndex={0} role="log" aria-label="Messages">
        {t.messages.map((m, i) => {
          const mine = m.direction === "out";
          const newDay = i === 0 || day(m.at) !== day(t.messages[i - 1].at);
          return (
            <div key={m.id}>
              {newDay && <p className="mb-4 text-center text-xs text-muted-foreground">{day(m.at)}</p>}
              <div className={cn("flex flex-col", mine ? "items-end" : "items-start")}>
                <div lang={t.language} className={cn("max-w-[min(34rem,85%)] rounded-xl px-3.5 py-2.5 text-sm whitespace-pre-line", mine ? "bg-primary text-primary-foreground" : "border bg-card")}>
                  {m.subject && t.channel === "email" && <span className="mb-1 block font-semibold">{m.subject}</span>}
                  {m.body}
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  {WHO[m.sender] ?? words(m.sender)}, {clock(m.at)}
                  {mine && m.simulated && ", simulated"}
                  {m.error && <span className="text-destructive">. {m.error}</span>}
                </p>
              </div>
            </div>
          );
        })}
        <div ref={end} />
      </div>
      {talk && t.status !== "closed" && <Reply t={t} />}
    </>
  );
}

function Reply({ t }: { t: Thread }) {
  const [text, setText] = useState(t.draft?.body ?? "");
  const [draft, setDraft] = useState(t.draft?.id ?? null);
  const [seen, setSeen] = useState(draft);
  const [key, setKey] = useState(newKey);
  const send = useAction(() => api(`/conversations/${t.id}/reply`, { body: { text, key, draft_id: draft } }), { onSuccess: () => (setText(""), setDraft(null), setKey(newKey())) });
  // Load each suggestion once, and never over something the person is writing.
  if (t.draft && t.draft.id !== seen && !text) {
    setSeen(t.draft.id);
    setDraft(t.draft.id);
    setText(t.draft.body);
  }
  return (
    <form
      className="border-t p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) send.mutate();
      }}
    >
      {draft && (
        <p className="mb-2 flex items-center gap-1.5 text-xs text-muted-foreground">
          <Sparkles className="size-3.5" aria-hidden />
          Suggested by the assistant. Check it before you send.
        </p>
      )}
      <div className="flex items-end gap-2">
        <Textarea
          aria-label="Reply"
          placeholder={t.channel !== "email" && t.status === "ai" ? "Reply yourself. The assistant steps back when you do." : "Write a reply"}
          value={text}
          rows={draft ? 5 : 2}
          maxLength={5000}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && text.trim() && !send.isPending) send.mutate();
          }}
        />
        <Button type="submit" size="icon-lg" aria-label="Send reply" disabled={!text.trim() || send.isPending}>
          <Send />
        </Button>
      </div>
    </form>
  );
}

function Visits() {
  const { now, can } = useApp();
  const q = useApi<Appointment[]>("/appointments");
  const set = useAction(({ id, status }: { id: string; status: string }) => api(`/appointments/${id}`, { method: "PATCH", body: { status } }), { success: "Updated" });
  return (
    <Load query={q} rows={6}>
      {(all) => {
        const t = new Date(now);
        const next = all.filter((a) => a.status === "booked" && new Date(a.ends_at) >= t);
        const overdue = all.filter((a) => a.status === "booked" && new Date(a.ends_at) < t);
        const past = all.filter((a) => a.status !== "booked").reverse();
        const list = (rows: Appointment[]) => (
          <ul className="divide-y text-sm">
            {rows.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
                <div className="min-w-0">
                  <p>
                    <span className="font-semibold tabular-nums">{dayTime(a.starts_at)}</span>
                    <Link href={`/crm/${a.lead_id}`} className="ml-3 underline-offset-4 hover:underline">
                      {a.lead}
                    </Link>
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {[a.kind, a.locality, a.phone, a.booked_by === "ai" ? "booked by the assistant" : "booked by your team"].filter(Boolean).join(", ")}
                    {a.calendar_status === "synced" && (
                      <>
                        , <CheckCheck className="inline size-3" aria-hidden /> in Google Calendar
                      </>
                    )}
                  </p>
                </div>
                <div className="flex items-center gap-1">
                  {a.status !== "booked" ? (
                    <Status value={a.status} />
                  ) : (
                    can("leads") && (
                      <>
                        {new Date(a.starts_at) < t && (
                          <>
                            <Button size="sm" variant="outline" onClick={() => set.mutate({ id: a.id, status: "completed" })}>
                              Done
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => set.mutate({ id: a.id, status: "no_show" })}>
                              Did not attend
                            </Button>
                          </>
                        )}
                        <Button size="sm" variant="ghost" onClick={() => set.mutate({ id: a.id, status: "cancelled" })}>
                          Cancel
                        </Button>
                      </>
                    )
                  )}
                </div>
              </li>
            ))}
          </ul>
        );
        return (
          <div className="space-y-5">
            {overdue.length > 0 && (
              <Panel title="How did these go?" note="Recording the outcome keeps your results accurate.">
                {list(overdue)}
              </Panel>
            )}
            <Panel title="Coming up">{next.length ? list(next) : <Empty title="No visits booked">The assistant offers free times to interested customers. You can also book from a customer&apos;s record.</Empty>}</Panel>
            {past.length > 0 && <Panel title="Past visits">{list(past.slice(0, 30))}</Panel>}
          </div>
        );
      }}
    </Load>
  );
}
