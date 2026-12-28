import type { MetadataRoute } from "next";
import { connection } from "next/server";

export default async function robots(): Promise<MetadataRoute.Robots> {
  await connection(); // the public address is a run-time setting
  return { rules: { userAgent: "*", allow: ["/p/"], disallow: "/" }, sitemap: `${process.env.PUBLIC_WEB_URL ?? "http://localhost:3100"}/sitemap.xml` };
}
