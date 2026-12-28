"use client";

import { CheckCircle2 } from "lucide-react";
import { useState } from "react";

import { Failed, Field, NativeSelect } from "@/components/bits";
import { EstimateView, EstimatorFields } from "@/components/estimator";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import type { EstimateResult, Estimator } from "@/lib/types";

const EN = {
  name: "Your name", phone: "Phone number", email: "Email (optional)", area: "Area", when: "When are you planning this?", message: "Anything we should know? (optional)", whatsapp: "You may also message me on WhatsApp", sending: "Sending…",
  times: ["Not sure yet", "This month", "In 1 to 3 months", "Later this year", "Just looking"], thanks: "Thank you. We have your enquiry.", next: "will contact you using the details you gave.", work: "Work it out", working: "Working it out…",
  calculator: "See what you could save", hint: "Rough figures from your own bill. We do not store them unless you send an enquiry.", included: "Your calculator figures are sent with this enquiry.",
};
const TA: typeof EN = {
  name: "உங்கள் பெயர்", phone: "தொலைபேசி எண்", email: "மின்னஞ்சல் (விருப்பம்)", area: "பகுதி", when: "எப்போது திட்டமிடுகிறீர்கள்?", message: "வேறு ஏதேனும் சொல்ல வேண்டுமா? (விருப்பம்)", whatsapp: "வாட்ஸ்அப்பிலும் எனக்கு செய்தி அனுப்பலாம்", sending: "அனுப்புகிறது…",
  times: ["இன்னும் முடிவு செய்யவில்லை", "இந்த மாதம்", "1 முதல் 3 மாதங்களில்", "இந்த ஆண்டின் பிற்பகுதியில்", "தகவலுக்காக மட்டும்"], thanks: "நன்றி. உங்கள் விசாரணை கிடைத்தது.", next: "நீங்கள் கொடுத்த விவரங்கள் மூலம் உங்களைத் தொடர்பு கொள்ளும்.", work: "கணக்கிடு", working: "கணக்கிடுகிறது…",
  calculator: "எவ்வளவு சேமிக்கலாம் என்று பாருங்கள்", hint: "உங்கள் கட்டணத்தை வைத்துக் கணக்கிடும் தோராயமான அளவுகள். விசாரணை அனுப்பினால் மட்டுமே சேமிக்கப்படும்.", included: "கணக்கீட்டு விவரங்களும் இந்த விசாரணையுடன் அனுப்பப்படும்.",
};

type Inputs = Record<string, string | number>;

/** The enquiry form and calculator share state, so people never enter their bill twice. */
export function Offer({ org, cta, consent, estimator, ta, campaign = "", referral = "", children }: { org: { name: string; slug: string }; cta: string; consent: string; estimator: Estimator | null; ta?: boolean; campaign?: string; referral?: string; children: React.ReactNode }) {
  const [inputs, setInputs] = useState<Inputs | null>(null);
  return (
    <>
      <div className="mx-auto grid max-w-6xl items-start gap-10 px-5 pt-6 pb-16 sm:px-8 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] lg:gap-16 lg:pt-14">
        <div>{children}</div>
        <Enquiry {...{ org, cta, consent, ta, campaign, referral, inputs }} />
      </div>
      {estimator && <Calculator org={org.slug} estimator={estimator} ta={ta} onInputs={setInputs} />}
    </>
  );
}

function Enquiry({ org, cta, consent, ta, campaign, referral, inputs }: { org: { name: string; slug: string }; cta: string; consent: string; ta?: boolean; campaign: string; referral: string; inputs: Inputs | null }) {
  const t = ta ? TA : EN;
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [error, setError] = useState<ApiError | null>(null);

  if (state === "done")
    return (
      <div id="enquire" role="status" className="rounded-2xl border bg-accent p-7">
        <CheckCircle2 className="size-7 text-primary" aria-hidden />
        <p className="mt-3 font-heading text-xl font-semibold">{t.thanks}</p>
        <p className="mt-1 text-sm">
          {org.name} {t.next}
        </p>
      </div>
    );

  return (
    <form
      id="enquire"
      className="grid scroll-mt-6 gap-4 rounded-2xl border bg-background p-6 sm:p-7"
      onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        const text = (k: string) => String(f.get(k) ?? "").trim();
        setState("busy");
        setError(null);
        try {
          await api("/public/leads", {
            body: {
              org: org.slug, name: text("name"), phone: text("phone"), email: text("email"), locality: text("locality"), timeline: text("timeline"), message: text("message"), company_url: text("company_url"),
              consent: f.has("consent"), whatsapp: f.has("whatsapp"), language: ta ? "ta" : "en", campaign_id: campaign, referral, attributes: inputs ?? {},
            },
          });
          setState("done");
        } catch (err) {
          setError(err as ApiError);
          setState("idle");
        }
      }}
    >
      <h2 className="text-xl font-semibold tracking-tight">{cta}</h2>
      <Field label={t.name} htmlFor="name">
        <Input id="name" name="name" autoComplete="name" required minLength={2} maxLength={120} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t.phone} htmlFor="phone">
          <Input id="phone" name="phone" type="tel" autoComplete="tel" required maxLength={30} />
        </Field>
        <Field label={t.area} htmlFor="locality">
          <Input id="locality" name="locality" autoComplete="address-level3" required maxLength={100} />
        </Field>
      </div>
      <Field label={t.email} htmlFor="email">
        <Input id="email" name="email" type="email" autoComplete="email" maxLength={200} />
      </Field>
      <Field label={t.when} htmlFor="timeline">
        <NativeSelect id="timeline" name="timeline">
          {EN.times.map((v, i) => (
            <option key={v} value={i ? v : ""}>
              {t.times[i]}
            </option>
          ))}
        </NativeSelect>
      </Field>
      <Field label={t.message} htmlFor="message">
        <Textarea id="message" name="message" rows={2} maxLength={2000} />
      </Field>
      <div className="absolute -left-[9999px]" aria-hidden>
        <label>
          Leave this empty
          <input name="company_url" tabIndex={-1} autoComplete="off" />
        </label>
      </div>
      <Tick name="consent" required>
        {consent}
      </Tick>
      <Tick name="whatsapp">{t.whatsapp}</Tick>
      {inputs && <p className="text-xs text-muted-foreground">{t.included}</p>}
      {error && <Failed error={error} />}
      <Button type="submit" size="lg" disabled={state === "busy"}>
        {state === "busy" ? t.sending : cta}
      </Button>
    </form>
  );
}

function Tick({ name, required, children }: { name: string; required?: boolean; children: React.ReactNode }) {
  return (
    <label className="flex items-start gap-2.5 text-sm">
      <input type="checkbox" name={name} required={required} className="mt-0.5 size-4 shrink-0 accent-primary" />
      <span>{children}</span>
    </label>
  );
}

function Calculator({ org, estimator, ta, onInputs }: { org: string; estimator: Estimator; ta?: boolean; onInputs: (v: Inputs) => void }) {
  const t = ta ? TA : EN;
  const [result, setResult] = useState<EstimateResult | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <section className="border-y bg-secondary/60">
      <div className="mx-auto max-w-6xl px-5 py-14 sm:px-8">
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const inputs = Object.fromEntries([...new FormData(e.currentTarget)].filter(([, v]) => v !== "")) as Inputs;
            for (const f of estimator.fields) if (f.type === "number" && f.key in inputs) inputs[f.key] = Number(inputs[f.key]);
            setBusy(true);
            setError(null);
            try {
              setResult(await api<EstimateResult>("/public/estimate", { body: { org, inputs } }));
              onInputs(inputs);
            } catch (err) {
              setError(err as ApiError);
            } finally {
              setBusy(false);
            }
          }}
        >
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">{t.calculator}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{t.hint}</p>
          </div>
          <div className="mt-6 flex flex-wrap items-start gap-4 *:min-w-52 *:flex-1">
            <EstimatorFields estimator={estimator} ta={ta} />
          </div>
          {error && (
            <div className="mt-4">
              <Failed error={error} />
            </div>
          )}
          <Button type="submit" size="lg" className="mt-5" disabled={busy}>
            {busy ? t.working : t.work}
          </Button>
        </form>
        {result && (
          <div className="mt-8 rounded-2xl border bg-card p-6 sm:p-7">
            <EstimateView r={result} ta={ta} />
          </div>
        )}
      </div>
    </section>
  );
}
