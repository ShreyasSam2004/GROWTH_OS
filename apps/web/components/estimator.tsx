"use client";

import { Field, NativeSelect } from "@/components/bits";
import { Input } from "@/components/ui/input";
import { words } from "@/lib/format";
import type { EstimateResult, Estimator } from "@/lib/types";

const TA_OPTION: Record<string, string> = { home: "வீடு", business: "வணிகம்" };

export function EstimatorFields({ estimator, defaults = {}, ta }: { estimator: Estimator; defaults?: Record<string, unknown>; ta?: boolean }) {
  return estimator.fields.map((f) => {
    const id = `est-${f.key}`;
    const label = `${(ta && f.label_ta) || f.label}${f.unit ? ` (${f.unit})` : ""}`;
    const initial = (defaults[f.key] ?? f.default ?? "") as string | number;
    return (
      <Field key={f.key} label={label} htmlFor={id} hint={f.required ? undefined : ta ? "விருப்பம்" : "Optional"}>
        {f.type === "select" ? (
          <NativeSelect id={id} name={f.key} defaultValue={String(initial || f.options[0])}>
            {f.options.map((o) => (
              <option key={o} value={o}>
                {ta ? (TA_OPTION[o] ?? words(o)) : words(o)}
              </option>
            ))}
          </NativeSelect>
        ) : (
          <Input id={id} name={f.key} type="number" inputMode="decimal" min={f.required ? 1 : 0} step="any" required={f.required} defaultValue={initial} />
        )}
      </Field>
    );
  });
}

/** Never shows a figure without the numbers behind it. */
export function EstimateView({ r, ta }: { r: EstimateResult; ta?: boolean }) {
  return (
    <div aria-live="polite">
      <p className="font-heading text-xl leading-snug font-semibold tracking-tight">{r.headline}</p>
      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3">
        {r.figures.map((f) => (
          <div key={f.label}>
            <dt className="text-xs text-muted-foreground">{f.label}</dt>
            <dd className="font-semibold tabular-nums">{f.value}</dd>
          </div>
        ))}
      </dl>
      {r.missing.map((m) => (
        <p key={m} className="mt-3 text-sm text-attention">
          {m}.
        </p>
      ))}
      <details className="mt-4 text-sm">
        <summary className="cursor-pointer font-medium underline-offset-4 hover:underline">{ta ? "இது எப்படிக் கணக்கிடப்பட்டது" : "How this is worked out"}</summary>
        <dl className="mt-2 grid gap-1 text-muted-foreground">
          {r.assumptions.map((a) => (
            <div key={a.label} className="flex justify-between gap-4">
              <dt>{a.label}</dt>
              <dd className="tabular-nums">{a.value}</dd>
            </div>
          ))}
        </dl>
      </details>
      <p className="mt-3 text-xs text-muted-foreground">{r.disclaimer}</p>
    </div>
  );
}
