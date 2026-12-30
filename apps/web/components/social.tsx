"use client";

import { ArrowDownRight, ArrowUpRight, Loader2, Pause, Play, RotateCw, Shuffle, type LucideIcon } from "lucide-react";
import { cn } from "cn";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Empty, Status, Tag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, useAction } from "@/lib/api";
import { day, dayTime, inr, num, plural, words } from "@/lib/format";
import { useJobs } from "@/lib/media-jobs";
import type { AdChange, AdSet, PlannedPost, SocialPost } from "@/lib/types";

export const mediaUrl = (id: string) => `/api/social/media/${id}`;

type Shown = { id: string | null | undefined; job?: string | null; alt: string; className?: string };

/** Orders a picture or video again after it could not be made. */
export function TryAgain({ job, className }: { job: string; className?: string }) {
  const { can } = useApp();
  const retry = useAction(() => api(`/social/media/jobs/${job}/retry`, { method: "POST" }));
  if (!can("campaigns")) return null;
  return (
    <Button type="button" size="sm" variant="outline" className={className} disabled={retry.isPending} onClick={() => retry.mutate()}>
      <RotateCw aria-hidden />
      Try again
    </Button>
  );
}

/** Stands in for a picture or video that the AI is still making, or could not make. */
function Waiting({ job, format, small, className }: { job: string; format: string; small?: boolean; className?: string }) {
  const [j] = useJobs([job]);
  const what = format === "reel" ? "video" : "picture";
  return (
    <div role="status" className={cn("grid aspect-[4/5] place-content-center justify-items-center gap-2 bg-muted p-3 text-center text-xs text-muted-foreground", className)}>
      {j?.status === "failed" ? (
        <>
          <p>{small ? "Not made" : j.error || `The ${what} could not be made.`}</p>
          {!small && <TryAgain job={job} />}
        </>
      ) : (
        <>
          <Loader2 className="size-5 animate-spin motion-reduce:animate-none" aria-hidden />
          <p>{small ? "Being made" : `The AI is making this ${what}. ${format === "reel" ? "It can take a few minutes." : "It takes about a minute."}`}</p>
        </>
      )}
    </div>
  );
}

/** The reason a picture could not be made, for places too small to show it on the picture itself. */
export function NotMade({ job }: { job: string }) {
  const [j] = useJobs([job]);
  if (j?.status !== "failed") return null;
  return (
    <div className="mt-1.5 space-y-2">
      <p className="text-destructive">{j.error}</p>
      <TryAgain job={job} />
    </div>
  );
}

/** The finished picture or video, exactly as it is stored and published. */
export function Media({ id, job, format = "image", alt, className }: Shown & { format?: string }) {
  if (!id && job) return <Waiting job={job} format={format} className={className} />;
  if (!id) return <div className={cn("grid place-items-center bg-muted text-xs text-muted-foreground", className)}>No picture yet</div>;
  if (format === "reel") return <video src={mediaUrl(id)} aria-label={alt} controls muted playsInline preload="none" poster={`${mediaUrl(id)}/still`} className={cn("bg-foreground object-contain", className)} />;
  // eslint-disable-next-line @next/next/no-img-element -- private, already sized, served with the session cookie
  return <img src={mediaUrl(id)} alt={alt} loading="lazy" className={cn("bg-muted object-contain", className)} />;
}

/** A small picture for lists. A reel shows its opening picture and plays in a window. */
export function Thumb({ id, job, format, alt, className }: Shown & { format: string }) {
  if (!id && job) return <Waiting small job={job} format={format} className={className} />;
  if (!id || format !== "reel") return <Media id={id} alt={alt} className={className} />;
  return (
    <Dialog>
      <DialogTrigger aria-label={`Play the reel. ${alt}`} className={cn("group relative overflow-hidden", className)}>
        {/* eslint-disable-next-line @next/next/no-img-element -- private, already sized, served with the session cookie */}
        <img src={`${mediaUrl(id)}/still`} alt="" loading="lazy" className="w-full bg-muted" />
        <span className="absolute inset-0 grid place-items-center">
          <span className="grid size-8 place-items-center rounded-full bg-foreground/75 text-background transition-colors group-hover:bg-foreground">
            <Play className="size-4 translate-x-px fill-current" aria-hidden />
          </span>
        </span>
      </DialogTrigger>
      <DialogContent className="w-fit max-w-[calc(100%-2rem)]">
        <DialogTitle>Reel</DialogTitle>
        <Media id={id} format="reel" alt={alt} className="aspect-[9/16] max-h-[75vh] rounded-lg" />
      </DialogContent>
    </Dialog>
  );
}

export type Group = { key: string; posts: SocialPost[]; first: SocialPost };

/** The same post on two platforms reads as one item. */
export function grouped(posts: SocialPost[]): Group[] {
  const map = new Map<string, SocialPost[]>();
  for (const p of posts) {
    const key = `${p.campaign_id}|${p.scheduled_at}|${p.format}|${p.media_id ?? p.media_job_id}|${p.caption}`;
    map.set(key, [...(map.get(key) ?? []), p]);
  }
  return [...map].map(([key, list]) => ({ key, posts: list, first: list[0] }));
}

/** When a post goes out. One that waits for a yes and was asked for "now" has no time of its own yet. */
export const goesOut = (p: SocialPost, format = dayTime) => (p.status === "draft" && p.timing === "now" ? "When approved" : format(p.scheduled_at));

/** What an approval would publish: every post with its picture, words and time. */
export function PostsPreview({ posts, now }: { posts: PlannedPost[]; now?: boolean }) {
  const [all, setAll] = useState(false);
  const same = (p: PlannedPost) => `${p.at}|${p.media_id ?? p.media_job}`;
  const items = [...posts.reduce((m, p) => m.set(same(p), [...(m.get(same(p)) ?? []), p]), new Map<string, PlannedPost[]>()).values()];
  const shown = all ? items : items.slice(0, 6);
  return (
    <div>
      <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((g) => {
          const text = g.find((p) => p.platform === "facebook") ?? g[0];
          return (
            <li key={text.id} className="overflow-hidden rounded-lg border bg-background">
              <Media id={text.media_id} job={text.media_job} format={text.format} alt={text.alt_text} className="aspect-[4/5] w-full" />
              <div className="p-4 text-sm">
                <p className="text-xs text-muted-foreground">
                  {now ? "Right away" : dayTime(text.at)}, {g.map((p) => words(p.platform)).join(" and ")}
                </p>
                <p className="mt-2 break-words whitespace-pre-line">{text.text}</p>
              </div>
            </li>
          );
        })}
      </ul>
      {items.length > 6 && (
        <Button size="sm" variant="ghost" className="mt-2" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${items.length} posts`}
        </Button>
      )}
    </div>
  );
}

const cost = (v: number | null) => (v ? inr(v) : "None yet");

/** Results for each audience and each version of the advert inside one campaign. */
export function AdResults({ sets }: { sets: AdSet[] }) {
  if (!sets.length) return <Empty title="Not started yet">Audiences and adverts appear here once the campaign is live.</Empty>;
  return (
    <div className="divide-y">
      {sets.map((s) => (
        <section key={s.id} className="py-4 first:pt-0 last:pb-0">
          <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1">
            <h3 className="flex items-center gap-2 font-sans text-sm font-semibold">
              {s.name}
              {s.status === "paused" && <Status value="paused" />}
            </h3>
            <p className="text-xs text-muted-foreground tabular-nums">
              {inr(s.spend)} of {inr(s.budget)} spent, {plural(s.leads, "lead")}
              {s.cost_per_lead ? ` at ${inr(s.cost_per_lead)} each` : ""}
            </p>
          </div>
          <Table className="mt-2">
            <TableHeader>
              <TableRow>
                <TableHead>Advert</TableHead>
                {["Reach", "Clicks", "Spent", "Leads", "Cost per lead"].map((h) => (
                  <TableHead key={h} className="text-right">
                    {h}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {s.ads.map((a) => (
                <TableRow key={a.id} className={a.status === "paused" ? "text-muted-foreground" : undefined}>
                  <TableCell>
                    <span className="flex min-w-52 items-center gap-3 whitespace-normal">
                      <Media id={a.media_id} alt="" className="size-11 shrink-0 rounded-md" />
                      <span>
                        {a.headline}
                        {a.status === "paused" && <span className="block text-xs">Paused</span>}
                      </span>
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{num(a.reach)}</TableCell>
                  <TableCell className="text-right tabular-nums">{num(a.clicks)}</TableCell>
                  <TableCell className="text-right tabular-nums">{inr(a.spend)}</TableCell>
                  <TableCell className="text-right tabular-nums">{num(a.leads)}</TableCell>
                  <TableCell className="text-right tabular-nums">{cost(a.cost_per_lead)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      ))}
    </div>
  );
}

const KIND: Record<string, LucideIcon> = { pause_ad: Pause, pause_audience: ArrowDownRight, move_budget: Shuffle, raise_budget: ArrowUpRight };

/** Every change made without asking, with the figures it was based on. */
export function Changes({ rows, empty }: { rows: AdChange[]; empty: string }) {
  if (!rows.length) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ol className="divide-y">
      {rows.map((x) => {
        const Icon = KIND[x.kind] ?? Shuffle;
        return (
          <li key={x.id} className="flex gap-3 py-3 first:pt-0 last:pb-0">
            <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
            <div className="min-w-0 text-sm">
              <p className="font-medium">{x.title}</p>
              <p className="mt-0.5 text-muted-foreground">{x.reason}</p>
              {x.evidence.length > 0 && (
                <dl className="mt-1.5 grid gap-x-3 text-xs sm:grid-cols-[auto_1fr]">
                  {x.evidence.map((e) => (
                    <div key={e.label} className="contents">
                      <dt className="text-muted-foreground">{e.label}</dt>
                      <dd className="tabular-nums">{e.value}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </div>
            <time className="ml-auto shrink-0 text-xs text-muted-foreground" dateTime={x.at}>
              {day(x.at)}
            </time>
          </li>
        );
      })}
    </ol>
  );
}

export function PostState({ posts }: { posts: SocialPost[] }) {
  const same = posts.every((p) => p.status === posts[0].status);
  return same ? (
    <Status value={posts[0].status} />
  ) : (
    <>
      {posts.map((p) => (
        <Tag key={p.id} tone={p.status === "failed" ? "bad" : p.status === "published" ? "good" : "plain"}>
          {words(p.platform)}: {p.status}
        </Tag>
      ))}
    </>
  );
}
