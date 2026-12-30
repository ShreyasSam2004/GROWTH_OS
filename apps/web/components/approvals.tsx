"use client";

import { AlertTriangle, Check, ChevronDown, ExternalLink, X } from "lucide-react";
import { cn } from "cn";
import Link from "next/link";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Simulated, Status } from "@/components/bits";
import { AudienceLine, ContentPreview } from "@/components/content-preview";
import { PostsPreview } from "@/components/social";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction } from "@/lib/api";
import { channelName, inr } from "@/lib/format";
import { useJobs, waitingFor } from "@/lib/media-jobs";
import type { Approval } from "@/lib/types";

/** One decision: what will happen, what it costs, exactly what goes out, then yes or no. */
export function ApprovalCard({ a, open: initial = false }: { a: Approval; open?: boolean }) {
  const { can, demo } = useApp();
  const [open, setOpen] = useState(initial);
  const [declining, setDeclining] = useState(false);
  const [note, setNote] = useState("");
  const decide = useAction((approve: boolean) => api<Approval>(`/approvals/${a.id}/decision`, { body: { approve, note } }), {
    success: (r) => (r.status === "rejected" ? "Declined. Nothing was sent." : r.status === "failed" ? undefined : r.kind === "publish_page" ? "Page published" : "Approved. Launching now."),
    onSuccess: () => setDeclining(false),
  });
  const retry = useAction(() => api(`/approvals/${a.id}/retry`, { method: "POST" }), { success: "Ready for a fresh decision" });
  const pending = a.status === "pending";
  const waiting = useJobs(pending ? waitingFor(a.payload) : []);
  const failed = waiting.some((j) => j?.status === "failed");
  const standing = a.kind === "autopilot" || a.kind === "email_repeat";
  const channel = standing ? a.kind : (a.payload.channel ?? "landing_page");
  const href = a.kind === "email_repeat" ? "/email" : a.kind === "autopilot" ? "/social?tab=autopilot" : a.subject_type === "campaign" ? `/campaigns/${a.subject_id}` : `/campaigns/pages/${a.subject_id}`;
  return (
    <article className={cn("rounded-xl border bg-card", pending && "border-attention-line")}>
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3 p-5">
        <div className="min-w-0 flex-1 basis-72">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span>{channelName(channel)}</span>
            {!pending && <Status value={a.status} />}
            {demo && !standing && <Simulated>Simulated in demo</Simulated>}
          </div>
          <h3 className="mt-1 font-sans text-[0.95rem] font-semibold">{a.title}</h3>
          <p className="mt-0.5 text-sm text-muted-foreground">{a.summary}</p>
          {a.decision_note && <p className="mt-2 text-sm">Your note: {a.decision_note}</p>}
        </div>
        <div className="flex items-center gap-2">
          {Number(a.amount) > 0 && <span className="mr-2 font-heading text-lg font-semibold tabular-nums">{inr(a.amount)}</span>}
          {pending && can("approve") && !declining && (
            <>
              <Button variant="outline" onClick={() => setDeclining(true)} disabled={decide.isPending}>
                <X aria-hidden />
                Decline
              </Button>
              <Button onClick={() => decide.mutate(true)} disabled={decide.isPending || waiting.length > 0}>
                <Check aria-hidden />
                {decide.isPending ? "Approving…" : "Approve"}
              </Button>
            </>
          )}
          {a.status === "failed" && can("approve") && (
            <Button variant="outline" onClick={() => retry.mutate()} disabled={retry.isPending}>
              Try again
            </Button>
          )}
        </div>
      </div>
      {a.status === "failed" && a.result.error && (
        <p className="mx-5 mb-4 flex items-start gap-2 rounded-lg bg-destructive/5 px-3 py-2 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
          {a.result.error}
        </p>
      )}
      {waiting.length > 0 && (
        <p role="status" className="px-5 pb-4 text-sm text-attention">
          {failed ? "A picture or video could not be made. Open the details to try again, or choose another kind of picture." : "The AI is still making the pictures. You can approve this as soon as you can see them."}
        </p>
      )}
      {pending && !can("approve") && <p className="px-5 pb-4 text-sm text-muted-foreground">An owner or admin needs to decide this.</p>}
      {declining && (
        <form
          className="mx-5 mb-5 grid gap-3 rounded-lg bg-muted p-4"
          onSubmit={(e) => {
            e.preventDefault();
            decide.mutate(false);
          }}
        >
          <label className="text-sm font-medium" htmlFor={`note-${a.id}`}>
            What should change? <span className="font-normal text-muted-foreground">Optional. Your team will see this.</span>
          </label>
          <Textarea id={`note-${a.id}`} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} autoFocus />
          <div className="flex gap-2">
            <Button type="submit" variant="destructive" disabled={decide.isPending}>
              Decline
            </Button>
            <Button type="button" variant="ghost" onClick={() => setDeclining(false)}>
              Back
            </Button>
          </div>
        </form>
      )}
      <div className="border-t">
        <div className="flex flex-wrap items-center justify-between gap-x-3 px-3 py-1.5">
          <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>
            <ChevronDown className={cn("transition-transform", open && "rotate-180")} aria-hidden />
            {open ? "Hide details" : "See exactly what goes out"}
          </Button>
          <div className="flex gap-1">
            {a.result.url && (
              <Button size="sm" variant="ghost" nativeButton={false} render={<a href={a.result.url} target="_blank" rel="noreferrer" />}>
                <ExternalLink aria-hidden />
                Open page
              </Button>
            )}
            <Button size="sm" variant="ghost" nativeButton={false} render={<Link href={href} />}>
              {pending ? "Edit" : "Open"}
            </Button>
          </div>
        </div>
        {open && (
          <div className="space-y-4 px-5 pt-1 pb-5">
            <AudienceLine channel={channel} audience={a.payload.audience} budget={a.payload.budget_total} daily={a.payload.daily_budget} />
            {standing && <p className="text-sm">{a.summary}</p>}
            {a.payload.posts?.length ? <PostsPreview posts={a.payload.posts} now={a.status === "pending" && a.payload.content?.timing === "now"} /> : a.payload.content && <ContentPreview channel={channel} content={a.payload.content} messages={a.payload.messages} />}
          </div>
        )}
      </div>
    </article>
  );
}
