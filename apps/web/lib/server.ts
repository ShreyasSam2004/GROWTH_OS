import "server-only";

import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { cache } from "react";

import type { Estimator, PageContent } from "./types";

export type PublicOrg = { name: string; slug: string; widget_key: string; demo: boolean };
export type PublicPage = { title: string; content: PageContent; language: "en" | "ta"; kind: string; org: PublicOrg; estimator: Estimator | null; consent: string };
export type PublicReferral = { org: PublicOrg; content: { headline: string; message: string; referrer_reward: string; friend_reward?: string; terms: string }; referrer: string | null; consent: string };

/** Fetch public data while rendering. Cached per request, so metadata and page share one call. */
export const publicData = cache(async <T,>(path: string): Promise<T> => {
  const forwarded = (await headers()).get("x-forwarded-for");
  const res = await fetch(`${process.env.INTERNAL_API_URL ?? "http://127.0.0.1:8100"}/api/public${path}`, { cache: "no-store", headers: forwarded ? { "X-Forwarded-For": forwarded } : {} });
  if (res.status === 429) throw new Error("Too many requests");
  if (res.status >= 400 && res.status < 500) notFound();
  if (!res.ok) throw new Error(`The API answered ${res.status}`);
  return res.json();
}) as <T>(path: string) => Promise<T>;
