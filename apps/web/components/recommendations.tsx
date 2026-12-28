"use client";

import { useRouter } from "next/navigation";

import { useApp } from "@/components/app-context";
import { Empty, Tag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { api, useAction } from "@/lib/api";
import type { Recommendation } from "@/lib/types";

export function Recommendations({ items, empty = "Recommendations appear once there are results to learn from." }: { items: Recommendation[]; empty?: string }) {
  if (!items.length) return <Empty title="Nothing to recommend yet">{empty}</Empty>;
  return (
    <ul className="divide-y">
      {items.map((r) => (
        <Item key={r.id} r={r} />
      ))}
    </ul>
  );
}

function Item({ r }: { r: Recommendation }) {
  const router = useRouter();
  const { can } = useApp();
  const act = useAction((verb: "accept" | "dismiss") => api<{ message: string; objective?: string }>(`/recommendations/${r.id}/${verb}`, { method: "POST" }), {
    success: (x) => x.message || undefined,
    onSuccess: (x) => {
      if (x.objective) router.push(`/agent?objective=${encodeURIComponent(x.objective)}`);
    },
  });
  const open = r.action.type === "open";
  return (
    <li className="py-4 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-sans text-sm font-semibold">{r.title}</h3>
        {r.data_quality === "limited" && <Tag tone="wait">Early signal, little data</Tag>}
      </div>
      <p className="mt-1 max-w-[70ch] text-sm text-muted-foreground">{r.rationale}</p>
      {r.evidence.length > 0 && (
        <dl className="mt-2.5 flex flex-wrap gap-x-6 gap-y-1.5 text-xs">
          {r.evidence.map((e) => (
            <div key={e.label} className="flex gap-1.5">
              <dt className="text-muted-foreground">{e.label}</dt>
              <dd className="font-medium tabular-nums">{e.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {r.status === "open" && can("campaigns") && (
        <div className="mt-3 flex gap-2">
          {r.action.type && (
            <Button size="sm" disabled={act.isPending} onClick={() => (open ? router.push(r.action.href ?? "/") : act.mutate("accept"))}>
              {r.action.label ?? "Do this"}
            </Button>
          )}
          <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => act.mutate("dismiss")}>
            Dismiss
          </Button>
        </div>
      )}
    </li>
  );
}
