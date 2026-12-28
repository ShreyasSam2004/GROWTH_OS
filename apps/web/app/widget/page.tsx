import type { Metadata } from "next";

import { Chat } from "./chat";

export const metadata: Metadata = { title: { absolute: "Chat" }, robots: { index: false } };

export default async function Page({ searchParams }: PageProps<"/widget">) {
  const q = await searchParams;
  const one = (k: string) => (typeof q[k] === "string" ? (q[k] as string).slice(0, 60) : "");
  return <Chat widgetKey={one("key")} campaign={one("c")} prefer={one("lang") === "ta" ? "ta" : "en"} />;
}
