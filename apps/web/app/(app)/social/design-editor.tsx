"use client";

import { RefreshCw, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { useApp } from "@/components/app-context";
import { Loading } from "@/components/bits";
import { SchemaForm, type Schema } from "@/components/schema-form";
import { Media } from "@/components/social";
import { Button } from "@/components/ui/button";
import { api, useAction, useApi } from "@/lib/api";
import { useJobs } from "@/lib/media-jobs";
import type { SocialOverview, SocialPost } from "@/lib/types";

type Design = { image?: { template?: string; scene?: string; take?: number }; clip?: { scene?: string; take?: number; seconds?: number }; scenes?: unknown[] } & Record<string, unknown>;
type Made = { design: string; media_id: string | null; job_id: string | null };

/** What the picture or video shows, with a look at it before it is used. `onReady` says whether the one on screen is the finished one. */
export function DesignEditor({ post, value, onChange, onReady }: { post: SocialPost; value: Record<string, unknown>; onChange: (d: Record<string, unknown>) => void; onReady: (ready: boolean) => void }) {
  const { demo } = useApp();
  const schema = useApi<Schema>("/social/design-schema");
  const social = useApi<SocialOverview>("/social");
  const d = value as Design;
  const reel = post.format === "reel";
  const [film, setFilm] = useState(!!d.clip?.scene);
  const [made, setMade] = useState<Made>({ design: JSON.stringify(value), media_id: post.media_id, job_id: post.media_job_id });
  const ai = reel ? film : d.image?.template === "ai";
  const same = made.design === JSON.stringify(value);
  const make = useAction((design: Design) => api<Omit<Made, "design">>("/social/media/make", { body: { format: post.format, design } }), { only: [], onSuccess: (r, design) => setMade({ ...r, design: JSON.stringify(design) }) });
  const [job] = useJobs(made.job_id && !made.media_id ? [made.job_id] : []);
  const state = job?.status;
  const busy = make.isPending || (!!made.job_id && !made.media_id && state !== "failed");
  const { mutate } = make;
  useEffect(() => {
    if (state === "done") mutate(JSON.parse(made.design) as Design); // the scene is there, so this puts the words on it
  }, [state, made.design, mutate]);
  const ready = same && !!made.media_id;
  useEffect(() => onReady(ready || !ai), [ready, ai, onReady]);

  if (!schema.data || !social.data) return <Loading rows={3} />;
  const can = social.data.ai_media;
  const what = reel ? "video" : "picture";
  const price = reel ? can.second_cost * (d.clip?.seconds ?? 8) : can.picture_cost;
  const again = () => {
    const next = reel ? { ...d, clip: { ...d.clip, take: (d.clip?.take ?? 1) + 1 } } : { ...d, image: { ...d.image, take: (d.image?.take ?? 1) + 1 } };
    onChange(next);
    make.mutate(next);
  };
  const described = !!(reel ? d.clip?.scene : d.image?.scene)?.trim();
  return (
    <div className="grid gap-5 sm:grid-cols-[minmax(0,1fr)_11rem]">
      <div className="min-w-0 space-y-4">
        {reel && (film || (can.connected && can.videos)) && (
          <fieldset className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
            <legend className="mb-1.5 font-medium">Kind of video</legend>
            {([true, false] as const).map((x) => (
              <label key={String(x)} className="flex items-center gap-2">
                <input
                  type="radio"
                  name="film"
                  className="size-4 accent-primary"
                  checked={film === x}
                  onChange={() => {
                    setFilm(x);
                    if (!x) onChange({ ...d, clip: { ...d.clip, scene: "" }, scenes: d.scenes?.length ? d.scenes : [{ headline: "", text: "" }, { headline: "", text: "" }] });
                  }}
                />
                {x ? "Made by AI, with sound" : "Words on your colours, silent"}
              </label>
            ))}
          </fieldset>
        )}
        <SchemaForm schema={schema.data} value={value} onChange={onChange} only={[reel ? (film ? "clip" : "scenes") : "image"]} />
      </div>
      <div className="space-y-3 text-xs text-muted-foreground">
        <Media id={made.media_id} job={made.job_id} format={post.format} alt={post.alt_text} className={`w-full max-w-44 rounded-lg ${reel ? "aspect-[9/16]" : "aspect-[4/5]"} ${same ? "" : "opacity-40"}`} />
        {ai && (
          <>
            {!same && <p>{`This is the old ${what}. Make the new one to see your change.`}</p>}
            <Button type="button" size="sm" variant="outline" disabled={busy || !described} onClick={same && made.media_id ? again : () => make.mutate(d)}>
              {same && made.media_id ? <RefreshCw aria-hidden /> : <Sparkles aria-hidden />}
              {busy ? `Making the ${what}…` : same && made.media_id ? "Make another version" : `Make the ${what}`}
            </Button>
            <p>{demo ? "The demo shows a sample that is not made by AI." : `A new ${what} costs about ₹${price.toFixed(price < 10 ? 2 : 0)} at Google. Changing only the words on it is free.`}</p>
          </>
        )}
      </div>
    </div>
  );
}
