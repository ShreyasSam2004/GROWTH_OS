"use client";

import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { toast } from "sonner";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code = "error",
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

export async function api<T = unknown>(path: string, init: { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal; headers?: Record<string, string> } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method: init.method ?? (init.body !== undefined || init.form ? "POST" : "GET"),
      headers: { "X-Requested-With": "growthos", ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}), ...init.headers },
      body: init.form ?? (init.body !== undefined ? JSON.stringify(init.body) : undefined),
      signal: init.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("Could not reach GrowthOS. Check your connection and try again.", 0, "network");
  }
  const text = await res.text();
  let data: Record<string, unknown> | null = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const e = (data?.error ?? {}) as { message?: string; code?: string };
    throw new ApiError(e.message ?? "The server is not responding. Try again in a moment.", res.status, e.code, e as Record<string, unknown>);
  }
  return data as T;
}

export function useApi<T>(path: string | null, options: { refetchInterval?: number | false | ((data: T | undefined) => number | false) } = {}) {
  const { refetchInterval } = options;
  return useQuery<T, ApiError>({
    queryKey: [path],
    queryFn: ({ signal }) => api<T>(path!, { signal }),
    enabled: path !== null,
    refetchInterval: typeof refetchInterval === "function" ? (q) => refetchInterval(q.state.data) : refetchInterval,
  });
}

/** A change to the server. Errors are shown to the person; everything on screen refreshes afterwards. */
export function useAction<V = void, R = unknown>(fn: (v: V) => Promise<R>, options: { success?: string | ((r: R, v: V) => string | undefined); onSuccess?: (r: R, v: V) => void; quiet?: boolean; only?: QueryKey[] } = {}) {
  const client = useQueryClient();
  return useMutation<R, ApiError, V>({
    mutationFn: fn,
    onSuccess: (r, v) => {
      const message = typeof options.success === "function" ? options.success(r, v) : options.success;
      if (message) toast.success(message);
      options.onSuccess?.(r, v);
      if (options.only) for (const queryKey of options.only) void client.invalidateQueries({ queryKey });
      else void client.invalidateQueries();
    },
    onError: (e) => {
      if (!options.quiet) toast.error(e.message);
    },
  });
}

export const newKey = () => crypto.randomUUID();
