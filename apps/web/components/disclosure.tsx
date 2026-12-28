import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

export function Disclosure({ summary, note, children, open }: { summary: ReactNode; note?: ReactNode; children: ReactNode; open?: boolean }) {
  return (
    <details open={open} className="group">
      <summary className="flex cursor-pointer list-none items-center gap-3 px-4 py-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <ChevronDown className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden />
        <span className="min-w-0 flex-1 font-medium">{summary}</span>
        {note && <span className="max-w-[50%] shrink-0 truncate text-xs text-muted-foreground">{note}</span>}
      </summary>
      <div className="px-4 pt-1 pb-4 pl-11">{children}</div>
    </details>
  );
}
