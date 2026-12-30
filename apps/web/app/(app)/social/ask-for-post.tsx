"use client";

import { Check, Pencil, Sparkles, Upload, X } from "lucide-react";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { NativeSelect, Simulated } from "@/components/bits";
import { Media } from "@/components/social";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction, useApi } from "@/lib/api";
import { dayTime, words } from "@/lib/format";
import { useJobs, waitingFor } from "@/lib/media-jobs";
import type { Approval, CampaignDetail, SocialOverview } from "@/lib/types";

import { useUpload } from "./account";
import { EditPost } from "./posts";

type Made = { campaign_id: string; approval: Pick<Approval, "id" | "payload">; own_words?: boolean; time_from?: "you" | "agent" };

/** One instruction in, one finished post out, and one decision. */
export function AskForPost({ d }: { d: SocialOverview }) {
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState("");
  const [made, setMade] = useState<Made | null>(null);
  const upload = useUpload("photo", setPhoto);
  const ask = useAction(() => api<Made>("/social/posts", { body: { request: text.trim(), photo_id: photo || null } }), { onSuccess: setMade });
  const done = () => {
    setMade(null);
    setText("");
    setPhoto("");
  };
  if (made) return <Preview made={made} update={setMade} done={done} back={() => setMade(null)} />;
  return (
    <form
      className="rounded-xl border bg-card p-5"
      onSubmit={(e) => {
        e.preventDefault();
        ask.mutate();
      }}
    >
      <label htmlFor="ask-post" className="font-heading text-lg font-semibold">
        Tell the agent what to post
      </label>
      <Textarea
        id="ask-post"
        rows={2}
        value={text}
        onChange={(e) => setText(e.target.value)}
        required
        minLength={3}
        maxLength={2500}
        disabled={ask.isPending}
        aria-describedby="ask-post-hint"
        className="mt-3 text-base md:text-base"
        placeholder="Post on Instagram tomorrow at 6 pm: We are closed for Pongal"
      />
      <p id="ask-post-hint" className="mt-2 text-xs text-muted-foreground">
        Say where and when, then what it should say. You can also describe the picture, or ask for a video. You see the finished post before anything goes out.
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button type="submit" size="lg" disabled={ask.isPending || upload.busy || text.trim().length < 3}>
          <Sparkles aria-hidden />
          {ask.isPending ? "Preparing your post…" : "Prepare post"}
        </Button>
        {photo && <Media id={photo} alt="" className="size-10 rounded-md object-cover" />}
        {d.photos.length > 0 && (
          <NativeSelect aria-label="Photo to use" className="w-48" value={photo} disabled={ask.isPending} onChange={(e) => setPhoto(e.target.value)}>
            <option value="">{d.ai_media.connected && d.ai_media.pictures ? "No photo, let AI make it" : "No photo, design one"}</option>
            {d.photos.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </NativeSelect>
        )}
        {upload.field}
        <Button type="button" variant="outline" onClick={upload.pick} disabled={upload.busy || ask.isPending}>
          <Upload aria-hidden />
          {upload.busy ? "Adding…" : "Upload a photo"}
        </Button>
      </div>
    </form>
  );
}

function Preview({ made, update, done, back }: { made: Made; update: (m: Made) => void; done: () => void; back: () => void }) {
  const { can, demo, settings } = useApp();
  const [editing, setEditing] = useState(false);
  const campaign = useApi<CampaignDetail>(`/campaigns/${made.campaign_id}`);
  // While the AI makes the picture, the request on the server changes. Always show and approve that one.
  const payload = campaign.data?.approvals.find((a) => a.id === made.approval.id)?.payload ?? made.approval.payload;
  const waiting = useJobs(waitingFor(payload)).length > 0;
  const { posts = [], content } = payload;
  const now = content?.timing === "now";
  const p = posts[0];
  const where = posts.map((x) => words(x.platform)).join(" and ");
  const approve = useAction(() => api(`/approvals/${made.approval.id}/decision`, { body: { approve: true } }), {
    success: now ? "Approved. It is on its way." : `Approved. It goes out on ${dayTime(p.at)}.`,
    onSuccess: done,
  });
  const discard = useAction<boolean>(() => api(`/campaigns/${made.campaign_id}/status`, { body: { status: "cancelled" } }), { success: "Discarded. Nothing was posted.", onSuccess: (_r, again) => (again ? back() : done()) });
  // An edit withdraws the old request, so what is approved is always the version on screen.
  const resubmit = useAction(() => api<Approval>(`/campaigns/${made.campaign_id}/submit`, { method: "POST" }), { onSuccess: (approval) => update({ campaign_id: made.campaign_id, approval }) });
  const busy = approve.isPending || discard.isPending || resubmit.isPending;
  return (
    <section aria-labelledby="your-post" className="rounded-xl border border-attention-line bg-card p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="your-post" className="text-lg font-semibold">
          {waiting ? "Your post is being made" : "Your post is ready to check"}
        </h2>
        {demo && <Simulated>Simulated in demo</Simulated>}
      </div>
      <div className="mt-4 grid gap-6 sm:grid-cols-[15rem_minmax(0,1fr)]">
        <Media id={p.media_id} job={p.media_job} format={p.format} alt={p.alt_text} className={`w-full max-w-60 rounded-lg ${p.format === "reel" ? "aspect-[9/16]" : "aspect-[4/5]"}`} />
        <div className="flex min-w-0 flex-col items-start gap-4 text-sm">
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-2">
            <dt className="text-muted-foreground">Where</dt>
            <dd className="font-medium">{where}</dd>
            <dt className="text-muted-foreground">When</dt>
            <dd>
              <span className="font-medium">{now ? "As soon as it is approved" : dayTime(p.at)}</span>
              {made.time_from === "agent" && <span className="block text-muted-foreground">You did not give a time, so the agent chose one.</span>}
            </dd>
            <dt className="text-muted-foreground">Words</dt>
            <dd>
              <span className="block max-w-[60ch] break-words whitespace-pre-line">{p.text}</span>
              {made.own_words === false && <span className="mt-1 block text-muted-foreground">Written by the agent from your request. Check that it is right.</span>}
            </dd>
          </dl>
          {settings.org.automation_paused && <p className="text-attention">Automation is paused, so this will not go out until you resume it.</p>}
          {!can("approve") && <p className="text-muted-foreground">An owner or admin has been asked to approve this.</p>}
          <div className="flex flex-wrap gap-2">
            {can("approve") ? (
              <Button size="lg" disabled={busy || editing || waiting} onClick={() => approve.mutate()}>
                <Check aria-hidden />
                {approve.isPending ? "Approving…" : now ? "Approve and post now" : "Approve and schedule"}
              </Button>
            ) : (
              <Button size="lg" onClick={done}>
                Done
              </Button>
            )}
            <Button size="lg" variant="outline" disabled={busy || !campaign.data} onClick={() => setEditing(true)}>
              <Pencil aria-hidden />
              Edit
            </Button>
            <Button size="lg" variant="ghost" disabled={busy} onClick={() => discard.mutate(true)}>
              Change my request
            </Button>
            <Button size="lg" variant="ghost" disabled={busy} onClick={() => discard.mutate(false)}>
              <X aria-hidden />
              Discard
            </Button>
          </div>
        </div>
      </div>
      {editing && campaign.data && <EditPost posts={campaign.data.posts.filter((x) => x.status === "draft")} close={() => setEditing(false)} saved={() => resubmit.mutate()} />}
    </section>
  );
}
