"use client";

import { Check, LoaderCircle, Sparkles, Square } from "lucide-react";
import { useRef } from "react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction } from "@/lib/api";
import { plural } from "@/lib/format";
import type { EmailOverview } from "@/lib/types";

/** One instruction in. While the agent works on it, its steps take the place of the box. */
export function AskForEmail({ d, text, setText }: { d: EmailOverview; text: string; setText: (v: string) => void }) {
  const box = useRef<HTMLTextAreaElement>(null);
  const ask = useAction(() => api("/email/requests", { body: { request: text.trim() } }), { onSuccess: () => setText("") });
  const run = d.run;
  if (run?.working && !run.repeated) return <Working run={run} />;
  const failed = run?.status === "failed" && !run.repeated && !ask.isPending ? run : null;
  return (
    <form
      className="rounded-xl border bg-card p-5"
      onSubmit={(e) => {
        e.preventDefault();
        ask.mutate();
      }}
    >
      <label htmlFor="ask-email" className="font-heading text-lg font-semibold">
        Tell the agent who to email
      </label>
      {failed && (
        <div role="alert" className="mt-3 rounded-lg bg-destructive/5 px-4 py-3 text-sm">
          <p>{failed.error}</p>
          <p className="mt-1 text-muted-foreground">
            You asked: {failed.objective}{" "}
            <button
              type="button"
              className="font-medium text-foreground underline underline-offset-4"
              onClick={() => {
                setText(failed.objective);
                box.current?.focus();
              }}
            >
              Change it
            </button>
          </p>
        </div>
      )}
      <Textarea
        ref={box}
        id="ask-email"
        rows={3}
        value={text}
        onChange={(e) => setText(e.target.value)}
        required
        minLength={5}
        maxLength={4000}
        disabled={ask.isPending}
        aria-describedby="ask-email-hint"
        className="mt-3 text-base md:text-base"
        placeholder="Find 10 new apartment buildings in Chennai and offer them a site visit"
      />
      <p id="ask-email-hint" className="mt-2 text-xs text-muted-foreground">
        To send your own words, put them after a colon: “Email our customers tomorrow at 9 am: We are closed for Pongal”. You check everything before it is sent.
      </p>
      <Button type="submit" size="lg" className="mt-4" disabled={ask.isPending || text.trim().length < 5}>
        <Sparkles aria-hidden />
        {ask.isPending ? "Starting…" : "Prepare emails"}
      </Button>
      {d.ideas.length > 0 && (
        <div className="mt-5 border-t pt-4">
          <h2 className="text-sm font-medium">Ideas for today</h2>
          <ul className="mt-2 flex flex-wrap gap-2">
            {d.ideas.map((i) => (
              <li key={i.key}>
                <Button
                  type="button"
                  variant="outline"
                  className="h-auto min-h-9 py-1.5 text-left whitespace-normal"
                  disabled={ask.isPending}
                  onClick={() => {
                    setText(i.request);
                    box.current?.focus();
                  }}
                >
                  {i.title}
                  {i.people > 0 && <span className="font-normal text-muted-foreground">{plural(i.people, "person", "people")}</span>}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </form>
  );
}

function Working({ run }: { run: NonNullable<EmailOverview["run"]> }) {
  const stop = useAction(() => api(`/runs/${run.id}/cancel`, { method: "POST" }), { success: "Stopping after the current step" });
  return (
    <section aria-labelledby="working" className="rounded-xl border bg-card p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="working" className="text-lg font-semibold">
            The agent is preparing your emails
          </h2>
          <p className="mt-1 max-w-[70ch] text-sm text-muted-foreground">{run.objective}</p>
        </div>
        <Button variant="outline" disabled={stop.isPending || stop.isSuccess} onClick={() => stop.mutate()}>
          <Square aria-hidden />
          Stop
        </Button>
      </div>
      <ol role="status" className="mt-4 space-y-2 text-sm">
        {run.steps.length === 0 && <li className="text-muted-foreground">Starting…</li>}
        {run.steps.map((s, i) => {
          const last = i === run.steps.length - 1;
          const Icon = last ? LoaderCircle : Check;
          return (
            <li key={s.seq} className="flex items-start gap-2.5">
              <Icon className={`mt-0.5 size-4 shrink-0 ${last ? "text-muted-foreground motion-safe:animate-spin" : "text-primary"}`} aria-hidden />
              <span className={last ? "font-medium" : "text-muted-foreground"}>
                {s.title}
                {s.type === "progress" && s.detail && <span className="block font-normal text-muted-foreground">{s.detail}</span>}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
