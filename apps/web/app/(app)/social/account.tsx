"use client";

import { AlertTriangle, Check, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { useApp } from "@/components/app-context";
import { Field, NativeSelect, Panel, Tag } from "@/components/bits";
import { Media } from "@/components/social";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { api, useAction } from "@/lib/api";
import { day } from "@/lib/format";
import type { SocialOverview } from "@/lib/types";

const OUTCOME: Record<string, string> = {
  cancelled: "You left Facebook before finishing, so nothing was connected.",
  expired: "That sign-in was no longer valid. Start again from here, in the same browser.",
  nopage: "Facebook did not share a Page. Start again and select your business Page when Facebook asks.",
  failed: "Facebook did not complete the sign-in. Try again in a moment.",
};

export function Account({ d, outcome }: { d: SocialOverview; outcome: string | null }) {
  const c = d.connection;
  return (
    <div className="max-w-4xl space-y-5">
      {outcome && OUTCOME[outcome] && !c.choosing && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
          {OUTCOME[outcome]}
        </p>
      )}
      {c.choosing ? <Choose key={c.choosing.pages[0]?.id} c={c.choosing} current={c} /> : <Connection c={c} />}
      <Brand key={JSON.stringify(d.brand)} d={d} />
      <AiMedia d={d} />
      <Photos d={d} />
    </div>
  );
}

type Conn = SocialOverview["connection"];

function Connection({ c }: { c: Conn }) {
  const { can } = useApp();
  const [leaving, setLeaving] = useState(false);
  const connect = useAction(() => api<{ url: string }>("/social/connect", { method: "POST" }), { onSuccess: (r) => window.location.assign(r.url) });
  const leave = useAction(() => api("/integrations/meta_ads", { method: "DELETE" }), { success: "Disconnected", onSuccess: () => setLeaving(false) });
  if (c.demo)
    return (
      <Panel title="Your Meta accounts">
        <p className="max-w-[60ch] text-sm text-muted-foreground">This demo never uses real accounts. In a live business, you connect your Facebook Page, Instagram account and ad account here by signing in at Facebook.</p>
      </Panel>
    );
  const rows = [["Facebook Page", c.page], ["Instagram", c.instagram && !/^\d+$/.test(c.instagram) ? `@${c.instagram}` : c.instagram], ["Ad account", c.ad_account], ["Lead form ID", c.lead_form_id]];
  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          Your Meta accounts {c.connected ? <Tag tone="good" icon={Check}>Connected</Tag> : <Tag>Not connected</Tag>}
        </span>
      }
    >
      {c.connected ? (
        <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2">
          {rows.map(([k, v]) => (
            <div key={k}>
              <dt className="text-xs text-muted-foreground">{k}</dt>
              <dd className="font-medium">{v || "Not set"}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="max-w-[60ch] text-sm text-muted-foreground">You sign in at Facebook, so GrowthOS never sees your password. You then choose which Page and ad account it may use, and you can take the access back at any time.</p>
      )}
      {c.expires_at && <p className="mt-3 text-xs text-muted-foreground">Facebook asks you to connect again by {day(c.expires_at)}.</p>}
      {c.problems.map((p) => (
        <p key={p} className="mt-3 text-sm text-attention">
          {p}
        </p>
      ))}
      {can("settings") ? (
        <div className="mt-5 flex flex-wrap items-center gap-2">
          {c.sign_in_available && (
            <Button onClick={() => connect.mutate()} disabled={connect.isPending} variant={c.connected ? "outline" : "default"}>
              {c.connected ? "Connect again or change accounts" : "Continue with Facebook"}
            </Button>
          )}
          {!c.sign_in_available && (
            <p className="text-sm text-muted-foreground">
              Signing in with Facebook is not set up on this server. You can{" "}
              <Link href="/integrations" className="font-medium text-foreground underline underline-offset-4">
                use an access token
              </Link>{" "}
              instead.
            </p>
          )}
          {c.connected && (
            <Button variant="ghost" onClick={() => setLeaving(true)}>
              Disconnect
            </Button>
          )}
        </div>
      ) : (
        <p className="mt-4 text-sm text-muted-foreground">An owner or admin can connect these accounts.</p>
      )}
      <Dialog open={leaving} onOpenChange={setLeaving}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Disconnect your Meta accounts?</DialogTitle>
            <DialogDescription>Scheduled posts will not be published. Adverts that are already running keep running at Meta until you pause them, so pause your campaigns first.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Stay connected</DialogClose>
            <Button variant="destructive" disabled={leave.isPending} onClick={() => leave.mutate()}>
              Disconnect
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Panel>
  );
}

function Choose({ c, current }: { c: NonNullable<Conn["choosing"]>; current: Conn }) {
  const router = useRouter();
  const [page, setPage] = useState(c.pages[0]?.id ?? "");
  const save = useAction((f: FormData) => api<{ todo: string[] }>("/social/connect", { method: "PUT", body: Object.fromEntries(f) }), {
    success: "Connected",
    onSuccess: (r) => {
      for (const t of r.todo) toast.warning(t, { duration: 12_000 });
      router.replace("/social?tab=account", { scroll: false });
    },
  });
  const chosen = c.pages.find((p) => p.id === page);
  const missing = Object.keys(c.missing) as (keyof typeof c.missing)[];
  const WHAT = { publish: "publishing posts", instagram: "Instagram", ads: "adverts" };
  return (
    <Panel title="Choose what GrowthOS may use" note="You signed in at Facebook. Nothing is connected until you save this.">
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(new FormData(e.currentTarget));
        }}
      >
        {missing.length > 0 && <p className="text-sm text-attention">Facebook did not grant everything needed for {missing.map((m) => WHAT[m]).join(" and ")}. You can continue, but that part will not work until you connect again and accept every permission.</p>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Facebook Page" htmlFor="m-page" hint={chosen?.instagram_name ? `Instagram: @${chosen.instagram_name}` : "No Instagram business account is linked to this Page"}>
            <NativeSelect id="m-page" name="page_id" value={page} onChange={(e) => setPage(e.target.value)} required>
              {c.pages.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Ad account" htmlFor="m-ad" hint="Pays for your adverts. Leave empty to publish posts only.">
            {c.ad_accounts.length ? (
              <NativeSelect id="m-ad" name="ad_account_id">
                <option value="">No ad account</option>
                {c.ad_accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name || a.id} ({a.currency})
                  </option>
                ))}
              </NativeSelect>
            ) : (
              <Input id="m-ad" name="ad_account_id" inputMode="numeric" placeholder="Numbers only" />
            )}
          </Field>
          <Field label="Lead form ID (optional)" htmlFor="m-form" hint="Needed for adverts. In Meta Business Suite, open Instant forms and copy the form's ID.">
            <Input id="m-form" name="lead_form_id" inputMode="numeric" defaultValue={current.lead_form_id} />
          </Field>
        </div>
        <Button type="submit" className="w-fit" disabled={save.isPending}>
          Connect these accounts
        </Button>
      </form>
    </Panel>
  );
}

export function useUpload(kind: "photo" | "logo", done?: (id: string) => void) {
  const input = useRef<HTMLInputElement>(null);
  const send = useAction(
    (file: File) => {
      const form = new FormData();
      form.set("file", file);
      return api<{ id: string }>(`/social/media?kind=${kind}`, { form });
    },
    { success: kind === "photo" ? "Photo added" : undefined, onSuccess: (r) => done?.(r.id) },
  );
  const field = (
    <input
      ref={input}
      type="file"
      accept="image/jpeg,image/png,image/webp"
      className="sr-only"
      tabIndex={-1}
      aria-hidden
      onChange={(e) => {
        const f = e.target.files?.[0];
        if (f) send.mutate(f);
        e.target.value = "";
      }}
    />
  );
  return { field, pick: () => input.current?.click(), busy: send.isPending };
}

function Brand({ d }: { d: SocialOverview }) {
  const { can } = useApp();
  const [b, setB] = useState(d.brand);
  const save = useAction((x: typeof b) => api("/social/brand", { method: "PUT", body: { primary: x.primary, accent: x.accent, handle: x.handle, logo_id: x.logo_id } }), { success: "Brand saved. New pictures will use it." });
  const logo = useUpload("logo", (logo_id) => save.mutate({ ...b, logo_id }));
  return (
    <Panel title="Your brand" note="Used in every picture and reel. Pictures that are already approved do not change.">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(b);
        }}
      >
        <fieldset disabled={!can("campaigns")} className="grid min-w-0 gap-5 sm:grid-cols-2">
          {(["primary", "accent"] as const).map((k) => (
            <Field key={k} label={k === "primary" ? "Main colour" : "Second colour"} htmlFor={`b-${k}`}>
              <div className="flex gap-2">
                <input type="color" aria-label={`Pick the ${k === "primary" ? "main" : "second"} colour`} value={b[k]} onChange={(e) => setB({ ...b, [k]: e.target.value })} className="h-9 w-12 shrink-0 cursor-pointer rounded-lg border border-input bg-card p-1" />
                <Input id={`b-${k}`} value={b[k]} onChange={(e) => setB({ ...b, [k]: e.target.value })} pattern="#[0-9a-fA-F]{6}" title="A colour like #14573f" required />
              </div>
            </Field>
          ))}
          <Field label="Shown beside your name" htmlFor="b-handle" hint="A website, phone number or @name">
            <Input id="b-handle" value={b.handle} onChange={(e) => setB({ ...b, handle: e.target.value })} maxLength={60} />
          </Field>
          <div className="text-sm">
            <p className="mb-1.5 font-medium">Logo</p>
            <div className="flex items-center gap-3">
              {b.logo_id && <Media id={b.logo_id} alt="Your logo" className="h-12 max-w-32 rounded-md border bg-card p-1" />}
              {logo.field}
              <Button type="button" variant="outline" onClick={logo.pick} disabled={logo.busy}>
                <Upload aria-hidden />
                {b.logo_id ? "Change" : "Upload"}
              </Button>
              {b.logo_id && (
                <Button type="button" variant="ghost" onClick={() => save.mutate({ ...b, logo_id: "" })}>
                  Remove
                </Button>
              )}
            </div>
          </div>
          <Button type="submit" className="w-fit" disabled={save.isPending || JSON.stringify(b) === JSON.stringify(d.brand)}>
            Save brand
          </Button>
        </fieldset>
      </form>
    </Panel>
  );
}

function AiMedia({ d }: { d: SocialOverview }) {
  const { can } = useApp();
  const m = d.ai_media;
  const save = useAction((x: { pictures: boolean; videos: boolean }) => api("/social/ai-media", { method: "PUT", body: x }), { success: "Saved. New posts will follow this." });
  return (
    <Panel title="AI pictures and videos" note="Made from a description for each post, with your words, name and logo added on top.">
      <div className="space-y-4 text-sm">
        {(["pictures", "videos"] as const).map((k) => (
          <label key={k} className="flex items-start gap-3">
            <Switch className="mt-0.5" checked={m[k]} disabled={!can("campaigns") || save.isPending} onCheckedChange={(on) => save.mutate({ pictures: m.pictures, videos: m.videos, [k]: on })} />
            <span>
              <span className="font-medium">{k === "pictures" ? "Make pictures with AI" : "Make reels with AI, with sound"}</span>
              <span className="block text-muted-foreground">
                {k === "pictures" ? `About ₹${m.picture_cost.toFixed(2)} each. Off means designs from your colours and words.` : `About ₹${Math.round(m.second_cost * 8)} for 8 seconds. Off means silent videos of your words.`}
              </span>
            </span>
          </label>
        ))}
        <p className="max-w-[70ch] text-muted-foreground">
          {m.demo ? (
            "This demo shows samples that are not made by AI, so nothing is charged."
          ) : m.connected ? (
            "Google AI is connected. Google bills your own account, and each picture and video counts towards your monthly data and AI limit."
          ) : (
            <>
              Not connected yet, so posts use designs for now.{" "}
              <Link href="/integrations" className="font-medium text-foreground underline underline-offset-4">
                Add your Google AI key
              </Link>
            </>
          )}{" "}
          Everything AI makes says “Made with AI” on it, because Meta and India’s rules ask for it.
        </p>
      </div>
    </Panel>
  );
}

function Photos({ d }: { d: SocialOverview }) {
  const { can } = useApp();
  const up = useUpload("photo");
  const remove = useAction((id: string) => api(`/social/media/${id}`, { method: "DELETE" }), { success: "Photo removed" });
  return (
    <Panel
      title="Your photos"
      note="Name each file after what it shows, because the agent goes by the name. Only add photos you may use, and ask people before showing them."
      action={
        can("campaigns") && (
          <>
            {up.field}
            <Button variant="outline" size="sm" onClick={up.pick} disabled={up.busy}>
              <Upload aria-hidden />
              {up.busy ? "Adding…" : "Add a photo"}
            </Button>
          </>
        )
      }
    >
      {d.photos.length ? (
        <ul className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {d.photos.map((p) => (
            <li key={p.id}>
              <Media id={p.id} alt={p.name} className="aspect-square w-full rounded-lg object-cover" />
              <div className="mt-1 flex items-center justify-between gap-1 text-xs">
                <span className="min-w-0 truncate">{p.name}</span>
                {can("campaigns") && (
                  <Button size="icon-sm" variant="ghost" aria-label={`Remove ${p.name}`} disabled={remove.isPending} onClick={() => remove.mutate(p.id)}>
                    <Trash2 />
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No photos yet. Your own photos are used as they are and never sent to the picture AI.</p>
      )}
    </Panel>
  );
}
