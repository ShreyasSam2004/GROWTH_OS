"use client";

import { Meter } from "@/components/bits";
import { inr } from "@/lib/format";
import type { Money } from "@/lib/types";

/** Spent and reserved against the limit the owner set. The server refuses anything beyond it. */
export function Budget({ money }: { money: Money }) {
  const limit = Number(money.limit);
  const spent = Number(money.spent);
  const reserved = Math.max(0, Number(money.committed) - spent); // committed includes what is already spent
  const rows = [
    { name: "Spent", value: spent, swatch: "bg-primary" },
    { name: "Reserved for live campaigns", value: reserved, swatch: "bg-primary/40" },
    { name: "Free", value: Math.max(0, limit - spent - reserved), swatch: "bg-border" },
  ];
  return (
    <div>
      <p className="font-heading text-2xl font-semibold tracking-tight tabular-nums">
        {inr(limit)} <span className="font-sans text-sm font-normal tracking-normal text-muted-foreground">this month</span>
      </p>
      <div className="mt-3">
        <Meter
          total={limit}
          label={`${inr(spent)} spent and ${inr(reserved)} reserved of ${inr(limit)}`}
          parts={[
            { name: `Spent ${inr(spent)}`, value: spent, className: "bg-primary" },
            { name: `Reserved ${inr(reserved)}`, value: reserved, className: "bg-primary/40" },
          ]}
        />
      </div>
      <dl className="mt-3 space-y-1.5 text-sm">
        {rows.map((r) => (
          <div key={r.name} className="flex items-center gap-2">
            <span className={`size-2.5 rounded-[3px] ${r.swatch}`} aria-hidden />
            <dt className="flex-1 text-muted-foreground">{r.name}</dt>
            <dd className="font-medium tabular-nums">{inr(r.value)}</dd>
          </div>
        ))}
        <div className="flex items-center gap-2 border-t pt-2">
          <dt className="flex-1 text-muted-foreground">Data and AI costs</dt>
          <dd className="tabular-nums">
            <span className="font-medium">{inr(money.api_spent)}</span> <span className="text-muted-foreground">of {inr(money.api_limit)}</span>
          </dd>
        </div>
      </dl>
    </div>
  );
}
