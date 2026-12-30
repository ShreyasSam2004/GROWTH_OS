"use client";

import { AlertTriangle } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";

import { useApp } from "@/components/app-context";
import { Load, PageHead, Simulated } from "@/components/bits";
import { useApi } from "@/lib/api";
import { day } from "@/lib/format";
import type { SocialOverview } from "@/lib/types";

import { Account } from "./account";
import { Autopilot } from "./autopilot";
import { Posts } from "./posts";
import { Results } from "./results";

const TABS = [
  ["results", "Results"],
  ["posts", "Posts"],
  ["autopilot", "Autopilot"],
  ["account", "Brand and account"],
] as const;

export function Social() {
  const params = useSearchParams();
  const router = useRouter();
  const { demo } = useApp();
  const tab = params.get("tab") ?? (params.get("connect") ? "account" : "results");
  const q = useApi<SocialOverview>("/social");
  const c = q.data?.connection;
  return (
    <>
      <PageHead title="Facebook & Instagram" note={demo ? "Posts and adverts here are simulated. Nothing reaches Meta and no money is spent." : "Posts, adverts and what they bring in."}>
        {demo && <Simulated>Simulated in demo</Simulated>}
      </PageHead>
      {c && !c.connected && tab !== "account" && (
        <Notice>
          No Facebook Page is connected, so nothing can be published. <Go tab="account">Connect your accounts</Go>
        </Notice>
      )}
      {c?.expires_soon && c.expires_at && (
        <Notice>
          Facebook ends this connection on {day(c.expires_at)}. <Go tab="account">Connect again</Go> before then to keep adverts running smoothly.
        </Notice>
      )}
      <nav aria-label="Facebook and Instagram sections" className="mb-6 flex gap-1 overflow-x-auto border-b">
        {TABS.map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-current={tab === k ? "page" : undefined}
            onClick={() => router.replace(`/social?tab=${k}`, { scroll: false })}
            className={`-mb-px border-b-2 px-3 py-2.5 text-sm whitespace-nowrap outline-none focus-visible:ring-3 focus-visible:ring-ring/50 ${tab === k ? "border-primary font-semibold" : "border-transparent text-muted-foreground hover:text-foreground"}`}
          >
            {label}
          </button>
        ))}
      </nav>
      {tab === "results" && <Results />}
      {tab !== "results" && (
        <Load query={q} rows={6}>
          {(d) => (
            <>
              {tab === "posts" && <Posts d={d} />}
              {tab === "autopilot" && <Autopilot key={JSON.stringify(d.policy)} d={d} />}
              {tab === "account" && <Account d={d} outcome={params.get("connect")} />}
            </>
          )}
        </Load>
      )}
    </>
  );
}

function Go({ tab, children }: { tab: string; children: React.ReactNode }) {
  return (
    <Link href={`/social?tab=${tab}`} className="font-medium underline underline-offset-4">
      {children}
    </Link>
  );
}

function Notice({ children }: { children: React.ReactNode }) {
  return (
    <p role="status" className="mb-5 flex items-start gap-2 rounded-lg border border-attention-line bg-attention-soft px-4 py-3 text-sm text-attention">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>{children}</span>
    </p>
  );
}
