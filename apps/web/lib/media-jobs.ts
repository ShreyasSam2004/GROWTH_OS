"use client";

import { useQueries, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { api } from "@/lib/api";
import type { MediaJob, PlannedPost } from "@/lib/types";

const JOBS = "/social/media/jobs/";

/** Follows orders for AI pictures and videos. When one is finished, the rest of the page is fetched again. */
export function useJobs(ids: string[]) {
  const client = useQueryClient();
  const list = useQueries({
    queries: ids.map((id) => ({
      queryKey: [`${JOBS}${id}`],
      queryFn: ({ signal }: { signal: AbortSignal }) => api<MediaJob>(`${JOBS}${id}`, { signal }),
      refetchInterval: (q: { state: { data?: MediaJob } }) => (q.state.data?.status === "failed" ? false : 4000),
    })),
  });
  // A finished order stays on screen for a moment, until what waited for it has its picture. So keep looking.
  const finished = Math.max(0, ...list.map((q) => (q.data?.status === "done" ? q.dataUpdatedAt : 0)));
  useEffect(() => {
    if (finished) void client.invalidateQueries({ predicate: (q) => !String(q.queryKey[0]).startsWith(JOBS) }, { cancelRefetch: false });
  }, [finished, client]);
  return list.map((q) => q.data);
}

type Waits = { media_id?: string | null; media_job?: string };

/** The orders an approval still waits for. */
export function waitingFor(payload: { posts?: PlannedPost[]; content?: Record<string, unknown> }): string[] {
  const c = (payload.content ?? {}) as Waits & { variants?: Waits[] };
  return [...new Set([...(payload.posts ?? []), c, ...(c.variants ?? [])].flatMap((x: Waits) => (x.media_job && !x.media_id ? [x.media_job] : [])))];
}
