import type { Metadata } from "next";

import { publicData } from "@/lib/server";

import { Unsubscribe } from "./unsubscribe";

export const metadata: Metadata = { title: { absolute: "Unsubscribe" }, robots: { index: false }, referrer: "no-referrer" };

export default async function Page({ params }: PageProps<"/u/[token]">) {
  const { token } = await params;
  const { org, address } = await publicData<{ org: string; address: string }>(`/unsubscribe/${encodeURIComponent(token)}`);
  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col justify-center px-6">
      <Unsubscribe token={token} org={org} address={address} />
    </main>
  );
}
