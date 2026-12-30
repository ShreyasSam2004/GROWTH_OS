"use client";

import { cn } from "cn";
import { useState, type ReactNode } from "react";

import { Tag } from "@/components/bits";
import { useApp } from "@/components/app-context";
import { Disclosure } from "@/components/disclosure";
import { Media } from "@/components/social";
import { Button } from "@/components/ui/button";
import { inr, plural, words } from "@/lib/format";
import type { Audience, PageContent } from "@/lib/types";

type FollowUp = { after_days: number; subject: string; body: string };
type Google = { keywords: string[]; negative_keywords?: string[]; headlines: string[]; descriptions: string[] };
type Meta = { primary_text: string; headline: string; description?: string; cta?: string; image_hash?: string; media_id?: string; media_job?: string; design?: { headline?: string }; variants?: Meta[] };
type Email = { subject: string; body: string; follow_ups?: FollowUp[] };
type Social = { theme?: string; posts?: { platform: string; text: string }[] };
type Referral = { headline: string; message: string; referrer_reward: string; friend_reward?: string; terms: string };

function Caption({ children }: { children: ReactNode }) {
  return <p className="mb-1.5 text-xs font-medium text-muted-foreground">{children}</p>;
}

/** Shows exactly what would go out, in the shape people will see it. */
export function ContentPreview({ channel, content, messages, url }: { channel: string; content: Record<string, unknown>; messages?: { to: string; subject: string; body: string }[]; url?: string }) {
  const c = content as unknown;
  if (channel === "google_ads") return <GooglePreview c={c as Google} url={url} />;
  if (channel === "meta_ads") return <MetaPreview c={c as Meta} />;
  if (channel === "email") return <EmailPreview c={c as Email} messages={messages} />;
  if (channel === "social") return <SocialPreview c={c as Social} />;
  if (channel === "referral") return <ReferralPreview c={c as Referral} />;
  return <PagePreview c={c as PageContent} />;
}

function GooglePreview({ c, url }: { c: Google; url?: string }) {
  const { org } = useApp();
  let shown = `${org.slug}.example`;
  try {
    if (url) shown = new URL(url).host;
  } catch {
    // keep the placeholder
  }
  return (
    <div className="grid gap-5 md:grid-cols-2">
      <div>
        <Caption>One way Google may combine it</Caption>
        <div className="rounded-lg border bg-background p-4">
          <p className="text-xs">
            <span className="font-semibold">Sponsored</span> · {shown}
          </p>
          <p className="mt-1 text-[1.05rem] leading-snug text-[#1a4fb4]">{c.headlines.slice(0, 3).join(" | ")}</p>
          <p className="mt-1 text-sm text-muted-foreground">{c.descriptions.slice(0, 2).join(" ")}</p>
        </div>
        {c.headlines.length > 3 && (
          <div className="mt-4">
            <Caption>Other headlines</Caption>
            <p className="text-sm">{c.headlines.slice(3).join(" · ")}</p>
          </div>
        )}
      </div>
      <div className="space-y-4">
        <div>
          <Caption>Shown when people search for</Caption>
          <Chips items={c.keywords} />
        </div>
        {!!c.negative_keywords?.length && (
          <div>
            <Caption>Never shown for</Caption>
            <Chips items={c.negative_keywords} />
          </div>
        )}
      </div>
    </div>
  );
}

export function Chips({ items }: { items: string[] }) {
  return (
    <ul className="flex flex-wrap gap-1.5">
      {items.map((k) => (
        <li key={k} className="rounded-md bg-muted px-2 py-0.5 text-[0.8rem]">
          {k}
        </li>
      ))}
    </ul>
  );
}

function MetaPreview({ c }: { c: Meta }) {
  const versions = [c, ...(c.variants ?? [])];
  return (
    <div>
      {versions.length > 1 && <Caption>{versions.length} versions run side by side, so the better ones can be kept</Caption>}
      <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-3">
        {versions.map((v, i) => (
          <MetaAdvert key={i} c={v} />
        ))}
      </div>
    </div>
  );
}

function MetaAdvert({ c }: { c: Meta }) {
  const { org } = useApp();
  return (
    <div className="overflow-hidden rounded-lg border bg-background">
      <div className="p-4 pb-3 text-sm">
        <p className="font-semibold">{org.name}</p>
        <p className="text-xs text-muted-foreground">Sponsored</p>
        <p className="mt-2 whitespace-pre-line">{c.primary_text}</p>
      </div>
      {c.media_id || c.media_job ? (
        <Media id={c.media_id} job={c.media_job} alt={c.design?.headline ?? c.headline} className="aspect-square w-full border-y" />
      ) : (
        <p className="grid aspect-[1.9] place-items-center border-y bg-muted px-6 text-center text-xs text-muted-foreground">{c.image_hash ? "Picture from your Meta library" : "The picture is made when you save"}</p>
      )}
      <div className="flex items-center justify-between gap-3 p-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold">{c.headline}</p>
          {c.description && <p className="text-xs text-muted-foreground">{c.description}</p>}
        </div>
        <span className="shrink-0 rounded-md bg-secondary px-3 py-1.5 text-xs font-semibold">{words((c.cta ?? "GET_QUOTE").toLowerCase())}</span>
      </div>
    </div>
  );
}

function EmailPreview({ c, messages }: { c: Email; messages?: { to: string; subject: string; body: string }[] }) {
  const [all, setAll] = useState(false);
  const shown = messages ? (all ? messages : messages.slice(0, 3)) : [];
  return (
    <div className="space-y-4">
      {messages?.length ? (
        <div>
          <Caption>{plural(messages.length, "person", "people")} will each get their own email</Caption>
          <div className="divide-y rounded-lg border bg-background">
            {shown.map((m, i) => (
              <Disclosure key={m.to} open={i === 0} summary={m.subject} note={m.to}>
                <p className="max-w-[70ch] text-sm whitespace-pre-line">{m.body}</p>
              </Disclosure>
            ))}
          </div>
          {messages.length > 3 && (
            <Button size="sm" variant="ghost" className="mt-2" onClick={() => setAll(!all)}>
              {all ? "Show fewer" : `Show all ${messages.length} emails`}
            </Button>
          )}
        </div>
      ) : (
        <div className="rounded-lg border bg-background p-4">
          <p className="font-semibold">{c.subject}</p>
          <p className="mt-2 max-w-[70ch] text-sm whitespace-pre-line">{c.body}</p>
        </div>
      )}
      {!!c.follow_ups?.length && (
        <div>
          <Caption>If there is no reply</Caption>
          <div className="divide-y rounded-lg border bg-background">
            {c.follow_ups.map((f) => (
              <Disclosure key={f.after_days} summary={f.subject} note={`After ${plural(f.after_days, "day")}`}>
                <p className="max-w-[70ch] text-sm whitespace-pre-line">{f.body}</p>
              </Disclosure>
            ))}
          </div>
        </div>
      )}
      <p className="text-xs text-muted-foreground">Every email carries your postal address and an unsubscribe link. Follow-ups stop on a reply, a booking or an opt-out.</p>
    </div>
  );
}

function SocialPreview({ c }: { c: Social }) {
  if (!c.posts?.length) return c.theme ? <p className="text-sm">{c.theme}</p> : null;
  return (
    <ul className="grid gap-3 md:grid-cols-2">
      {c.posts.map((p, i) => (
        <li key={i} className="rounded-lg border bg-background p-4 text-sm">
          <Tag>{p.platform === "google_business" ? "Google Business Profile" : words(p.platform)}</Tag>
          <p className="mt-2 whitespace-pre-line">{p.text}</p>
        </li>
      ))}
    </ul>
  );
}

function ReferralPreview({ c }: { c: Referral }) {
  return (
    <div className="max-w-xl rounded-lg border bg-background p-4 text-sm">
      <p className="font-heading text-lg font-semibold">{c.headline}</p>
      <p className="mt-1 whitespace-pre-line">{c.message}</p>
      <dl className="mt-4 grid gap-3 sm:grid-cols-2">
        <div>
          <dt className="text-xs text-muted-foreground">Your customer gets</dt>
          <dd className="font-medium">{c.referrer_reward}</dd>
        </div>
        {c.friend_reward && (
          <div>
            <dt className="text-xs text-muted-foreground">Their friend gets</dt>
            <dd className="font-medium">{c.friend_reward}</dd>
          </div>
        )}
      </dl>
      <p className="mt-4 text-xs text-muted-foreground">{c.terms}</p>
    </div>
  );
}

function PagePreview({ c, className }: { c: PageContent; className?: string }) {
  return (
    <div className={cn("rounded-lg border bg-background", className)}>
      <div className="border-b p-5">
        <p className="font-heading text-xl font-semibold tracking-tight">{c.headline}</p>
        {c.subheadline && <p className="mt-1.5 max-w-[60ch] text-sm text-muted-foreground">{c.subheadline}</p>}
        <span className="mt-3 inline-block rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground">{c.cta}</span>
        {c.show_estimator && <span className="ml-3 text-xs text-muted-foreground">Includes the savings calculator and an enquiry form</span>}
      </div>
      <div className="divide-y">
        {c.sections?.map((s) => (
          <Disclosure key={s.heading} summary={s.heading}>
            <p className="max-w-[70ch] text-sm whitespace-pre-line">{s.body}</p>
          </Disclosure>
        ))}
        {!!c.faqs?.length && (
          <Disclosure summary={plural(c.faqs.length, "question and answer", "questions and answers")}>
            <dl className="max-w-[70ch] space-y-3 text-sm">
              {c.faqs.map((f) => (
                <div key={f.question}>
                  <dt className="font-medium">{f.question}</dt>
                  <dd className="text-muted-foreground">{f.answer}</dd>
                </div>
              ))}
            </dl>
          </Disclosure>
        )}
      </div>
    </div>
  );
}

export function AudienceLine({ channel, audience, budget, daily }: { channel?: string; audience?: Audience; budget?: string; daily?: string }) {
  const groups = audience?.audiences ?? [];
  const bits = [
    Number(budget) > 0 && `${inr(budget)} in total, about ${inr(daily)} a day`,
    audience?.days && (channel === "google_ads" || channel === "meta_ads") && `Runs for ${plural(audience.days, "day")}`,
    !groups.length && audience?.areas?.length && `Shown in ${audience.areas.join(", ")}`,
  ].filter(Boolean);
  if (!bits.length) return null;
  return (
    <div className="space-y-2 text-sm text-muted-foreground">
      <p>{bits.join(". ")}.</p>
      {groups.length > 0 && (
        <ul className="space-y-1">
          {groups.map((g) => (
            <li key={g.name}>
              <span className="font-medium text-foreground">{g.name}</span>: people aged {g.age_min} to {g.age_max} in {g.areas.join(", ") || "no known area"}
              {groups.length > 1 && Number(budget) > 0 && `, starting with ${inr(Number(budget) / groups.length)}`}
              {!!g.unknown?.length && <span className="text-attention">. Not found on the map: {g.unknown.join(", ")}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
