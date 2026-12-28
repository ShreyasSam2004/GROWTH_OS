import { AlertTriangle, Ban, Check, CircleDashed, Clock, FlaskConical, Pause, type LucideIcon } from "lucide-react";
import { cn } from "cn";
import type { ComponentProps, ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { words } from "@/lib/format";

export function PageHead({ title, note, children }: { title: string; note?: ReactNode; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1 className="text-[1.65rem] leading-tight font-semibold tracking-[-0.02em]">{title}</h1>
        {note && <p className="mt-1 max-w-[65ch] text-sm text-muted-foreground">{note}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

export function Panel({ title, note, action, children, className, flush }: { title?: ReactNode; note?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={cn("min-w-0 rounded-xl border bg-card", className)}>
      {(title || action) && (
        <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-4 pb-3">
          <div className="min-w-0">
            <h2 className="text-[0.95rem] font-semibold">{title}</h2>
            {note && <p className="mt-0.5 text-[0.8rem] text-muted-foreground">{note}</p>}
          </div>
          {action}
        </div>
      )}
      <div className={cn(!flush && "px-5 pb-5", !title && !action && !flush && "pt-5")}>{children}</div>
    </section>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-2 py-6">
      <p className="font-medium">{title}</p>
      {children && <p className="max-w-[55ch] text-sm text-muted-foreground">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Failed({ error, retry }: { error: { message: string }; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm">
      <span className="flex items-center gap-2">
        <AlertTriangle className="size-4 shrink-0 text-destructive" aria-hidden />
        {error.message}
      </span>
      {retry && (
        <Button size="sm" variant="outline" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Loading({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn("space-y-3", className)} aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-10 w-full" />
      ))}
    </div>
  );
}

/** Renders the right one of loading, error and content for a query. */
export function Load<T>({ query, rows, children }: { query: { data?: T; error: { message: string } | null; refetch: () => unknown }; rows?: number; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.error) return <Failed error={query.error} retry={() => void query.refetch()} />;
  return <Loading rows={rows} />;
}

type Tone = "good" | "wait" | "bad" | "plain" | "live";
const TONES: Record<Tone, string> = {
  good: "bg-accent text-accent-foreground",
  live: "bg-accent text-accent-foreground",
  wait: "bg-attention-soft text-attention",
  bad: "bg-destructive/8 text-destructive",
  plain: "bg-muted text-muted-foreground",
};

export function Tag({ tone = "plain", icon: Icon, children, className }: { tone?: Tone; icon?: LucideIcon; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium whitespace-nowrap", TONES[tone], className)}>
      {Icon && <Icon className="size-3" aria-hidden />}
      {children}
    </span>
  );
}

const STATUS: Record<string, [Tone, LucideIcon, string?]> = {
  draft: ["plain", CircleDashed], pending_approval: ["wait", Clock, "Needs approval"], pending: ["wait", Clock, "Needs approval"], waiting_approval: ["wait", Clock, "Needs your decision"],
  launching: ["wait", Clock, "Waiting for provider"], active: ["live", Check, "Live"], running: ["live", Clock, "Working"], queued: ["plain", Clock], paused: ["wait", Pause], completed: ["good", Check, "Finished"],
  failed: ["bad", AlertTriangle], cancelled: ["plain", Ban], published: ["live", Check], approved: ["good", Check], executing: ["wait", Clock, "Launching"], executed: ["good", Check, "Done"], rejected: ["plain", Ban],
  sent: ["good", Check], delivered: ["good", Check], bounced: ["bad", AlertTriangle], skipped: ["plain", Ban, "Not sent"], sending: ["wait", Clock], booked: ["good", Check], no_show: ["bad", AlertTriangle, "Did not attend"],
  scheduled: ["plain", Clock], archived: ["plain", Ban],
};

export function Status({ value }: { value: string }) {
  const [tone, icon, label] = STATUS[value] ?? ["plain", CircleDashed];
  return (
    <Tag tone={tone} icon={icon}>
      {label ?? words(value)}
    </Tag>
  );
}

export function Simulated({ children = "Simulated" }: { children?: ReactNode }) {
  return (
    <Tag tone="plain" icon={FlaskConical} className="border border-dashed border-input bg-transparent">
      {children}
    </Tag>
  );
}

/** Score as a number with a thin bar. Confidence is shown beside it because a high score on thin data is a guess. */
export function Score({ value, confidence, className }: { value: number; confidence?: number; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 tabular-nums", className)} title={confidence !== undefined ? `Score ${value} of 100. Data confidence ${confidence}%.` : undefined}>
      <span className="w-6 text-right font-semibold">{value}</span>
      <span className="h-1 w-10 overflow-hidden rounded-full bg-border max-sm:hidden" aria-hidden>
        <span className="block h-full rounded-full bg-primary" style={{ width: `${value}%` }} />
      </span>
      {confidence !== undefined && <span className="text-xs text-muted-foreground max-sm:hidden">{confidence}% known</span>}
    </span>
  );
}

export function Field({ label, hint, error, children, htmlFor, className }: { label: string; hint?: ReactNode; error?: string; children: ReactNode; htmlFor?: string; className?: string }) {
  return (
    <div className={cn("grid content-start gap-1.5", className)}>
      <label htmlFor={htmlFor} className="text-sm font-medium">
        {label}
      </label>
      {children}
      {hint && !error && <p className="text-xs text-muted-foreground">{hint}</p>}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}

export function NativeSelect({ className, ...props }: ComponentProps<"select">) {
  return (
    <select
      className={cn("h-9 w-full min-w-0 rounded-lg border border-input bg-card px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40 disabled:opacity-50", className)}
      {...props}
    />
  );
}

export function Meter({ parts, total, label }: { parts: { value: number; className: string; name: string }[]; total: number; label: string }) {
  return (
    <div role="img" aria-label={label} className="flex h-2 gap-[2px] overflow-hidden rounded-full bg-border">
      {parts.map((p) => (
        <span key={p.name} title={p.name} className={p.className} style={{ width: `${total > 0 ? Math.min(100, (p.value / total) * 100) : 0}%` }} />
      ))}
    </div>
  );
}
