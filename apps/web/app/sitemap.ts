import type { MetadataRoute } from "next";
import { connection } from "next/server";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  await connection(); // read at request time, because pages are published at any moment
  const base = process.env.PUBLIC_WEB_URL ?? "http://localhost:3100";
  const res = await fetch(`${process.env.INTERNAL_API_URL ?? "http://127.0.0.1:8100"}/api/public/sitemap`, { cache: "no-store" });
  if (!res.ok) throw new Error(`The API answered ${res.status}`);
  const pages: { path: string; updated: string | null }[] = await res.json();
  return pages.map((p) => ({ url: `${base}${p.path}`, lastModified: p.updated ?? undefined }));
}
