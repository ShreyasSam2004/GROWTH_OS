"use client";

import { ExternalLink, Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Field, Load, Panel, Tag } from "@/components/bits";
import { goesOut, grouped, NotMade, PostState, Thumb, type Group } from "@/components/social";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction, useApi } from "@/lib/api";
import { clock, dateKey, fromField, num, toField, words } from "@/lib/format";
import type { SocialOverview, SocialPost } from "@/lib/types";

import { AskForPost } from "./ask-for-post";
import { DesignEditor } from "./design-editor";

const OPEN = ["draft", "scheduled", "failed"];

export function Posts({ d }: { d: SocialOverview }) {
  const { can, now } = useApp();
  const q = useApi<SocialPost[]>("/social/posts", { refetchInterval: 30_000 });
  return (
    <div className="space-y-5">
      {can("campaigns") && <AskForPost d={d} />}
      {!d.ai_media.connected && (
        <p className="text-sm text-muted-foreground">
          Pictures are designed from your colours and words. To have AI make the pictures and videos,{" "}
          <Link href="/integrations" className="font-medium text-foreground underline underline-offset-4">
            connect Google AI
          </Link>
          .
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-[65ch] text-sm text-muted-foreground">
          {d.in_force && d.policy.posts_per_week > 0
            ? `The agent keeps about ${d.policy.posts_per_week} posts a week on this calendar${d.policy.publish === "ask" ? " and asks before publishing them" : ""}.`
            : "Approved posts are published at the times shown. Turn on Autopilot to keep the calendar filled."}
        </p>
        {can("campaigns") && <NewPlan />}
      </div>
      <Load query={q} rows={6}>
        {(posts) => {
          const groups = grouped(posts);
          const ahead = groups.filter((g) => g.posts.some((p) => p.status !== "published"));
          const past = groups.filter((g) => g.posts.every((p) => p.status === "published")).reverse();
          return (
            <>
              <Panel title="Coming up">
                {ahead.length ? (
                  <Days groups={ahead} today={dateKey(now)} />
                ) : (
                  <Empty title="Nothing on the calendar">Ask for a plan and the agent writes the posts, makes the pictures and picks the times.</Empty>
                )}
              </Panel>
              {past.length > 0 && (
                <Panel title="Published in the last two weeks">
                  <Days groups={past} today={dateKey(now)} />
                </Panel>
              )}
            </>
          );
        }}
      </Load>
    </div>
  );
}

function Days({ groups, today }: { groups: Group[]; today: string }) {
  const days = Object.entries(Object.groupBy(groups, (g) => dateKey(g.first.scheduled_at)));
  return (
    <ol className="divide-y">
      {days.map(([date, list]) => (
        <li key={date} className="grid grid-cols-[minmax(0,1fr)] gap-x-6 gap-y-3 py-4 first:pt-0 last:pb-0 sm:grid-cols-[7rem_minmax(0,1fr)]">
          <h3 className="font-sans text-sm font-semibold">{date === today ? "Today" : new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${date}T00:00:00Z`))}</h3>
          <ul className="space-y-4">
            {list!.map((g) => (
              <Item key={g.key} g={g} />
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}

function Item({ g }: { g: Group }) {
  const { can } = useApp();
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const p = g.first;
  const open = g.posts.filter((x) => OPEN.includes(x.status));
  const mayEdit = can("campaigns") && open.length > 0 && (open.every((x) => x.status === "draft") || can("approve"));
  const remove = useAction(async () => {
    for (const x of open) await api(`/social/posts/${x.id}`, { method: "DELETE" });
  }, { success: "Taken off the calendar", onSuccess: () => setRemoving(false) });
  const error = g.posts.find((x) => x.error)?.error;
  const sum = (k: "reach" | "engagements") => g.posts.reduce((n, x) => n + (x.metrics[k] ?? 0), 0);
  return (
    <li className="flex gap-4">
      <Thumb id={p.media_id} job={p.media_job_id} format={p.format} alt={p.alt_text} className="w-24 shrink-0 self-start rounded-lg sm:w-28" />
      <div className="min-w-0 flex-1 text-sm">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">{goesOut(p, clock)}</span>
          {g.posts.map((x) => words(x.platform)).join(" and ")}
          {p.format === "reel" && <Tag>Reel</Tag>}
          <PostState posts={g.posts} />
        </div>
        <p className="mt-1.5 line-clamp-3 max-w-[70ch] whitespace-pre-line">{p.caption}</p>
        <p className="mt-1 truncate text-xs text-muted-foreground">{p.hashtags.map((h) => `#${h}`).join(" ")}</p>
        {error && <p className="mt-1.5 text-destructive">{error}</p>}
        {!p.media_id && p.media_job_id && <NotMade job={p.media_job_id} />}
        {sum("reach") > 0 && (
          <p className="mt-1.5 text-xs text-muted-foreground tabular-nums">
            {num(sum("reach"))} reached, {num(sum("engagements"))} engaged
          </p>
        )}
        <div className="mt-1.5 -ml-2.5 flex flex-wrap gap-1">
          {mayEdit && (
            <>
              <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
                <Pencil aria-hidden />
                Edit
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setRemoving(true)}>
                <Trash2 aria-hidden />
                Remove
              </Button>
            </>
          )}
          {p.status === "draft" && (
            <Button size="sm" variant="ghost" nativeButton={false} render={<Link href={`/campaigns/${p.campaign_id}`} />}>
              {p.plan_status === "pending_approval" ? "Review and approve" : "Send for approval"}
            </Button>
          )}
          {g.posts
            .filter((x) => x.permalink)
            .map((x) => (
              <Button key={x.id} size="sm" variant="ghost" nativeButton={false} render={<a href={x.permalink} target="_blank" rel="noreferrer" />}>
                Open on {words(x.platform)}
                <ExternalLink aria-hidden />
              </Button>
            ))}
        </div>
      </div>
      {editing && <EditPost posts={open} close={() => setEditing(false)} />}
      <Dialog open={removing} onOpenChange={setRemoving}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Take this post off the calendar?</DialogTitle>
            <DialogDescription>It will not be published on {open.map((x) => words(x.platform)).join(" or ")}. This cannot be undone.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Keep it</DialogClose>
            <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate()}>
              Remove post
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </li>
  );
}

export function EditPost({ posts, close, saved }: { posts: SocialPost[]; close: () => void; saved?: () => void }) {
  const p = posts[0];
  const [caption, setCaption] = useState(p.caption);
  const [tags, setTags] = useState(p.hashtags.join(" "));
  const [at, setAt] = useState(toField(p.scheduled_at));
  const [design, setDesign] = useState(p.design);
  const [ready, setReady] = useState(false);
  const draft = posts.every((x) => x.status === "draft");
  const save = useAction(async () => {
    const body = { caption, hashtags: tags.split(/[\s,#]+/).filter(Boolean), design, ...(at !== toField(p.scheduled_at) ? { scheduled_at: fromField(at) } : {}) };
    for (const x of posts) await api(`/social/posts/${x.id}`, { method: "PATCH", body });
  }, { success: saved ? undefined : draft ? "Saved. Send the plan for approval when ready." : "Saved and approved", onSuccess: () => (saved?.(), close()) });
  return (
    <Dialog open onOpenChange={(o) => !o && close()}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>Edit post</DialogTitle>
          <DialogDescription>
            {draft ? "Any approval already requested is withdrawn, so what goes out is always what was approved." : "This post is approved. Saving your change approves the new version."}
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-5"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Caption" htmlFor="p-caption">
            <Textarea id="p-caption" rows={6} value={caption} onChange={(e) => setCaption(e.target.value)} required minLength={2} maxLength={1800} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Hashtags" htmlFor="p-tags" hint="Up to eight, separated by spaces">
              <Input id="p-tags" value={tags} onChange={(e) => setTags(e.target.value)} />
            </Field>
            <Field label="Publish at" htmlFor="p-at" hint={draft && p.timing === "now" ? "Goes out when approved, unless you change this" : undefined}>
              <Input id="p-at" type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} required />
            </Field>
          </div>
          <DesignEditor post={p} value={design} onChange={setDesign} onReady={setReady} />
          <DialogFooter className="sm:items-center">
            {!draft && !ready && <p className="text-xs text-muted-foreground sm:mr-auto">{`Saving approves the ${p.format === "reel" ? "video" : "picture"}, so it has to be finished first.`}</p>}
            <Button type="submit" disabled={save.isPending || (!draft && !ready)}>
              {save.isPending ? (p.format === "reel" ? "Making the video…" : "Saving…") : draft ? "Save" : "Save and approve"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function NewPlan() {
  const [open, setOpen] = useState(false);
  const make = useAction(
    (f: FormData) =>
      api<{ campaign_id: string }>("/social/plans", {
        body: { theme: f.get("theme"), posts: Number(f.get("posts")), reels: Number(f.get("reels")), posts_per_week: Number(f.get("week")), platforms: f.getAll("platform") },
      }),
    { success: "Your posts are ready to review", onSuccess: () => setOpen(false) },
  );
  return (
    <Dialog open={open} onOpenChange={(o) => !make.isPending && setOpen(o)}>
      <DialogTrigger render={<Button />}>
        <Plus aria-hidden />
        Plan posts
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Plan posts</DialogTitle>
          <DialogDescription>The agent writes the captions, makes the pictures and chooses the times. Nothing is published until it is approved.</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            make.mutate(new FormData(e.currentTarget));
          }}
        >
          <Field label="What should these posts help with?" htmlFor="n-theme">
            <Textarea id="n-theme" name="theme" rows={2} required minLength={5} maxLength={300} placeholder="Answer what people ask before booking a visit" />
          </Field>
          <div className="grid grid-cols-3 gap-4">
            <Field label="Posts" htmlFor="n-posts">
              <Input id="n-posts" name="posts" type="number" min={1} max={12} defaultValue={4} required />
            </Field>
            <Field label="Of these, reels" htmlFor="n-reels">
              <Input id="n-reels" name="reels" type="number" min={0} max={3} defaultValue={1} required />
            </Field>
            <Field label="Posts a week" htmlFor="n-week">
              <Input id="n-week" name="week" type="number" min={1} max={14} defaultValue={4} required />
            </Field>
          </div>
          <fieldset className="flex gap-6 text-sm">
            <legend className="mb-1.5 font-medium">Where</legend>
            {["facebook", "instagram"].map((x) => (
              <label key={x} className="flex items-center gap-2">
                <input type="checkbox" name="platform" value={x} defaultChecked className="size-4 accent-primary" />
                {words(x)}
              </label>
            ))}
          </fieldset>
          <DialogFooter>
            <Button type="submit" disabled={make.isPending}>
              {make.isPending ? "Writing the posts…" : "Make the plan"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
