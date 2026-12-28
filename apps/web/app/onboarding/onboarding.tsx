"use client";

import { Check } from "lucide-react";
import { cn } from "cn";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Failed, Field, Load, Loading, NativeSelect } from "@/components/bits";
import { BusinessForm, IntelligenceEditor, type Intelligence, type Profile } from "@/components/business-profile";
import { ImportCustomers } from "@/components/import-customers";
import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, useAction, useApi } from "@/lib/api";
import type { Industry, Me } from "@/lib/types";

const STEPS = ["Your business", "How you sell", "Check what we learned"];

export function Onboarding() {
  const router = useRouter();
  const wantsNew = useSearchParams().get("new") === "1";
  const me = useApi<Me>("/auth/me");
  const signedOut = me.error?.status === 401;
  const org = me.data?.org;
  const creating = me.data && (wantsNew || !org);
  const done = me.data && !wantsNew && org?.onboarded;
  const [reviewing, setReviewing] = useState<Intelligence | null>(null);

  useEffect(() => {
    if (signedOut) router.replace("/login");
    else if (done) router.replace("/");
  }, [signedOut, done, router]);

  const step = creating ? 0 : reviewing ? 2 : 1;
  return (
    <div className="mx-auto max-w-5xl px-5 py-8 sm:px-10">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <Logo />
        <ol className="flex flex-wrap gap-x-6 gap-y-2 text-sm" aria-label="Progress">
          {STEPS.map((s, i) => (
            <li key={s} aria-current={i === step ? "step" : undefined} className={cn("flex items-center gap-2", i === step ? "font-semibold" : "text-muted-foreground")}>
              <span className={cn("grid size-5 place-items-center rounded-full border text-xs", i < step && "border-primary bg-primary text-primary-foreground", i === step && "border-primary text-primary")}>{i < step ? <Check className="size-3" aria-label="Done" /> : i + 1}</span>
              {s}
            </li>
          ))}
        </ol>
      </header>
      <main className="py-10">
        {me.error && !signedOut && <Failed error={me.error} retry={() => void me.refetch()} />}
        {!me.data && !me.error && <Loading />}
        {creating && <Create cancel={org ? () => router.push("/") : undefined} />}
        {me.data && !creating && !done && org && (reviewing ? <Review value={reviewing} back={() => setReviewing(null)} /> : <Details key={org.id} onReady={setReviewing} />)}
      </main>
    </div>
  );
}

function Create({ cancel }: { cancel?: () => void }) {
  const industries = useApi<Industry[]>("/industries");
  const [mode, setMode] = useState<"demo" | "live">("demo");
  const create = useAction((b: Record<string, unknown>) => api("/orgs", { body: b }), { onSuccess: () => window.location.assign("/onboarding") });
  return (
    <form
      className="max-w-xl"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate({ ...Object.fromEntries(new FormData(e.currentTarget)), mode });
      }}
    >
      <h1 className="text-3xl font-semibold tracking-tight">Tell us about your business</h1>
      <div className="mt-8 grid gap-6">
        <Field label="Business name" htmlFor="name">
          <Input id="name" name="name" required minLength={2} maxLength={100} />
        </Field>
        <Field label="Industry" htmlFor="industry" hint="Sets sensible customer groups, questions and calculators. You can change the details later.">
          <NativeSelect id="industry" name="industry" required defaultValue="">
            <option value="" disabled>
              Choose one
            </option>
            {industries.data?.map((i) => (
              <option key={i.key} value={i.key}>
                {i.label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <fieldset>
          <legend className="mb-2 text-sm font-medium">How do you want to start?</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {(
              [
                ["demo", "Demo workspace", "Made-up prospects and results. Nothing is sent and no money is spent. No accounts needed."],
                ["live", "Live workspace", "Real prospects and campaigns. Connect your own accounts under Integrations first."],
              ] as const
            ).map(([k, title, text]) => (
              <label key={k} className={cn("cursor-pointer rounded-lg border bg-card p-4 has-focus-visible:ring-3 has-focus-visible:ring-ring/50", mode === k && "border-primary bg-accent")}>
                <input type="radio" name="mode-choice" className="sr-only" checked={mode === k} onChange={() => setMode(k)} />
                <span className="font-medium">{title}</span>
                <span className="mt-1 block text-sm text-muted-foreground">{text}</span>
              </label>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted-foreground">A workspace cannot be switched between demo and live, so sample data never mixes with real customers. You can add another at any time.</p>
        </fieldset>
        <div className="flex gap-2">
          <Button type="submit" size="lg" disabled={create.isPending}>
            Continue
          </Button>
          {cancel && (
            <Button type="button" size="lg" variant="ghost" onClick={cancel}>
              Cancel
            </Button>
          )}
        </div>
      </div>
    </form>
  );
}

function Details({ onReady }: { onReady: (v: Intelligence) => void }) {
  const profile = useApi<Profile>("/profile");
  const analyse = useAction(() => api<Intelligence>("/profile/analyse", { method: "POST" }), { onSuccess: onReady });
  if (analyse.isPending)
    return (
      <div role="status">
        <h1 className="text-3xl font-semibold tracking-tight">Studying your business</h1>
        <p className="mt-2 text-muted-foreground">Reading your website and what you told us. This usually takes under a minute.</p>
        <Loading rows={5} className="mt-8 max-w-xl" />
      </div>
    );
  return (
    <Load query={profile} rows={8}>
      {(p) => (
        <div className="max-w-3xl">
          <h1 className="text-3xl font-semibold tracking-tight">How {p.name} sells</h1>
          <p className="mt-2 mb-8 text-muted-foreground">The more specific you are, the better the agent chooses who to contact and what to say.</p>
          <BusinessForm profile={p} onSaved={() => analyse.mutate()} submit="Save and analyse" />
          <div className="mt-8 flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card p-4">
            <p className="text-sm">
              <span className="font-medium">Have a customer list?</span> <span className="text-muted-foreground">Import it now so existing customers are never approached as new ones.</span>
            </p>
            <ImportCustomers existing label="Import customers" />
          </div>
        </div>
      )}
    </Load>
  );
}

function Review({ value, back }: { value: Intelligence; back: () => void }) {
  return (
    <div>
      <h1 className="text-3xl font-semibold tracking-tight">Check what we learned</h1>
      <p className="mt-2 mb-8 max-w-[65ch] text-muted-foreground">
        Correct anything that is wrong. This guides every plan, message and answer.{" "}
        <button type="button" onClick={back} className="font-medium text-primary underline underline-offset-4">
          Go back to your details
        </button>
      </p>
      <IntelligenceEditor value={value} onDone={() => window.location.assign("/agent")} submit="Confirm and continue" />
    </div>
  );
}
