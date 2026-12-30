"use client";

import Link from "next/link";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Load, PageHead, Panel, Simulated } from "@/components/bits";
import { ImportCustomers } from "@/components/import-customers";
import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";
import { dayTime, num, plural } from "@/lib/format";
import type { EmailOverview, EmailResult } from "@/lib/types";

import { AskForEmail } from "./ask";
import { Check } from "./check";
import { Repeats } from "./repeats";

export function EmailMarketing() {
  const q = useApi<EmailOverview>("/email", { refetchInterval: (d) => (d?.run?.working ? 1500 : d?.campaigns.some((c) => c.progress === "sending" || c.status === "launching") ? 5000 : 30_000) });
  return (
    <>
      <PageHead title="Email marketing" note="Say who to email and what about. The agent finds the people, writes the emails, sends them once you approve, and stops when someone replies." />
      <Load query={q} rows={6}>
        {(d) => <Page d={d} />}
      </Load>
    </>
  );
}

function Page({ d }: { d: EmailOverview }) {
  const { can, demo } = useApp();
  const [text, setText] = useState("");
  return (
    <div className="space-y-5">
      {!demo && !d.connected && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-attention-soft px-4 py-3 text-sm text-attention">
          <p>Connect your mailbox before anything can be sent. You can prepare emails until then.</p>
          <Button size="sm" variant="outline" nativeButton={false} render={<Link href="/integrations" />}>
            Connect mailbox
          </Button>
        </div>
      )}
      {can("campaigns") && <AskForEmail d={d} text={text} setText={setText} />}
      {d.waiting.map((w) => (
        <Check key={w.id} w={w} again={setText} />
      ))}
      {d.repeats.length > 0 && <Repeats rows={d.repeats} />}
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <Results d={d} />
        <People d={d} />
      </div>
    </div>
  );
}

function progress(c: EmailResult) {
  if (c.progress === "scheduled" && c.send_at) return `Goes out ${dayTime(c.send_at)}`;
  if (c.progress === "sending") return `Sending, ${num(c.queued)} to go`;
  if (c.progress === "following_up") return `${plural(c.follow_ups, "follow-up")} waiting`;
  return { launching: "Starting", paused: "Paused", failed: "Failed" }[c.progress] ?? "Finished";
}

const COLUMNS: { key: "sent" | "replied" | "interested" | "visits" | "opted_out" | "bounced"; label: string }[] = [
  { key: "sent", label: "Sent" },
  { key: "replied", label: "Replied" },
  { key: "interested", label: "Interested" },
  { key: "visits", label: "Visits" },
  { key: "opted_out", label: "Opted out" },
  { key: "bounced", label: "Bounced" },
];

function Results({ d }: { d: EmailOverview }) {
  return (
    <Panel
      title="Emails sent"
      note={d.campaigns.length ? "People, not messages. Last 90 days." : undefined}
      flush={d.campaigns.length > 0}
      action={
        d.unread > 0 && (
          <Link href="/conversations" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
            Read {plural(d.unread, "new reply", "new replies")}
          </Link>
        )
      }
    >
      {d.campaigns.length ? (
        <div className="overflow-x-auto border-t">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-xs text-muted-foreground">
                <th scope="col" className="px-5 py-2 font-medium">
                  Email
                </th>
                {COLUMNS.map((c) => (
                  <th key={c.key} scope="col" className="px-3 py-2 text-right font-medium whitespace-nowrap last:pr-5">
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y">
              {d.campaigns.map((c) => (
                <tr key={c.id}>
                  <td className="min-w-56 px-5 py-3">
                    <Link href={`/campaigns/${c.id}`} className="line-clamp-2 font-medium underline-offset-4 hover:underline">
                      {c.name}
                    </Link>
                    <span className="mt-0.5 block text-xs text-muted-foreground">
                      {progress(c)}
                      {c.failed > 0 && `, ${num(c.failed)} not sent`}
                    </span>
                    {c.last_error && <span className="mt-0.5 block text-xs text-destructive">{c.last_error}</span>}
                  </td>
                  {COLUMNS.map((x) => (
                    <td key={x.key} className={`px-3 py-3 text-right align-top tabular-nums last:pr-5 ${c[x.key] ? "" : "text-muted-foreground"}`}>
                      {num(c[x.key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title="No emails sent yet">Replies, booked visits and opt-outs show here once your first email goes out.</Empty>
      )}
    </Panel>
  );
}

function People({ d }: { d: EmailOverview }) {
  const { can, demo } = useApp();
  const p = d.people;
  const rows = (
    [
      ["Have no email address", p.no_address],
      ["Have not agreed to emails", p.not_agreed],
      ["Opted out, or the address fails", p.opted_out],
    ] as const
  ).filter(([, n]) => n > 0);
  return (
    <Panel title="Who you can email">
      <p className="font-heading text-2xl leading-none font-semibold tabular-nums">{num(p.can_email)}</p>
      <p className="mt-1.5 text-sm text-muted-foreground">of your saved customers and leads</p>
      {rows.length > 0 && (
        <dl className="mt-4 divide-y border-t text-sm">
          {rows.map(([label, n]) => (
            <div key={label} className="flex justify-between gap-4 py-2">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="tabular-nums">{num(n)}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="mt-3 border-t pt-3 text-sm text-muted-foreground">
        {num(d.sent_today)} of {num(d.daily_cap)} emails sent today. Anything over the limit goes out the next day.
      </p>
      {demo ? (
        <p className="mt-3">
          <Simulated>No real emails leave the demo</Simulated>
        </p>
      ) : (
        d.from_email && <p className="mt-1 text-sm break-words text-muted-foreground">Sent from {d.from_email}</p>
      )}
      {can("leads") && (
        <div className="mt-4">
          <ImportCustomers existing label="Import customers" />
        </div>
      )}
    </Panel>
  );
}
