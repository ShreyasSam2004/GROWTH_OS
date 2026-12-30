import type { MetadataRoute } from "next";
import { connection } from "next/server";

export default async function robots(): Promise<MetadataRoute.Robots> {
  await connection(); // the public address is a run-time setting
  // Meta fetches pictures and videos for approved posts from the media path, and respects this file.
  return { rules: { userAgent: "*", allow: ["/p/", "/api/public/media/"], disallow: "/" }, sitemap: `${process.env.PUBLIC_WEB_URL ?? "http://localhost:3100"}/sitemap.xml` };
}
