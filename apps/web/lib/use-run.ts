"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { useApi } from "./api";
import type { RunDetail, RunEvent } from "./types";

export const mergeEvents = (a: RunEvent[], b: RunEvent[]) => [...new Map([...a, ...b].map((e) => [e.seq, e])).values()].sort((x, y) => x.seq - y.seq);

const live = (status?: string) => status === "queued" || status === "running";

/** A run and its events. New events arrive over a stream; the browser reconnects and resumes on its own. */
export function useRun(id: string | null) {
  const client = useQueryClient();
  const path = id ? `/runs/${id}` : null;
  const query = useApi<RunDetail>(path, { refetchInterval: (d) => (live(d?.status) ? 3000 : d?.approvals.some((a) => ["pending", "approved", "executing"].includes(a.status)) ? 5000 : false) });
  const [streamed, setStreamed] = useState<{ id: string | null; events: RunEvent[] }>({ id, events: [] });
  const [connected, setConnected] = useState(true);
  const active = live(query.data?.status);

  useEffect(() => {
    if (!id || !active) return;
    const known = client.getQueryData<RunDetail>([`/runs/${id}`])?.events.at(-1)?.seq ?? 0;
    const source = new EventSource(`/api/runs/${id}/events?after=${known}`);
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false);
    source.onmessage = (m) => {
      const e = JSON.parse(m.data) as RunEvent;
      setStreamed((s) => ({ id, events: s.id === id ? mergeEvents(s.events, [e]) : [e] }));
    };
    source.addEventListener("done", () => {
      source.close();
      void client.invalidateQueries();
    });
    return () => source.close();
  }, [id, active, client]);

  const events = useMemo(() => mergeEvents(query.data?.events ?? [], streamed.id === id ? streamed.events : []), [query.data?.events, streamed, id]);
  return { query, events, active, connected };
}

export type Step = { seq: number; kind: "say" | "work" | "note"; title: string; notes: RunEvent[]; state: "running" | "done" | "error"; at: string; tone?: "wait" | "good" | "bad" };

const HIDDEN = new Set(["update_plan"]); // the plan has its own panel

/** Folds raw events into the steps a person cares about: what was done and what came of it. */
export function steps(events: RunEvent[]): Step[] {
  const out: Step[] = [];
  let open: Step | null = null;
  for (const e of events) {
    const tool = String(e.data.tool ?? "");
    if (tool && HIDDEN.has(tool)) continue;
    if (e.type === "tool_start") {
      const last = out.at(-1);
      // The same kind of work several times in a row reads as one step.
      if (last && last.kind === "work" && last.title === e.title) open = Object.assign(last, { state: "running" as const });
      else out.push((open = { seq: e.seq, kind: "work", title: e.title, notes: [], state: "running", at: e.created_at }));
    } else if (e.type === "tool_end") {
      if (open) open.state = e.data.ok === false ? "error" : "done";
      open = null;
    } else if (e.type === "tool_error") {
      if (open) open.notes.push(e);
      else out.push({ seq: e.seq, kind: "note", title: e.title, notes: e.detail ? [{ ...e, title: e.detail, detail: "" }] : [], state: "error", at: e.created_at, tone: "bad" });
    } else if (e.type === "progress" && open) open.notes.push(e);
    else if (e.type === "message") out.push({ seq: e.seq, kind: "say", title: e.title, notes: [], state: "done", at: e.created_at });
    else if (e.type !== "queued" && e.type !== "check")
      out.push({
        seq: e.seq, kind: "note", title: e.title, notes: e.detail && e.type !== "waiting_approval" ? [{ ...e, title: e.detail, detail: "" }] : [], state: "done", at: e.created_at,
        tone: e.type === "waiting_approval" ? "wait" : e.type === "failed" ? "bad" : e.type === "completed" ? "good" : undefined,
      });
  }
  return out;
}
