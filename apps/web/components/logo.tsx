import { cn } from "cn";

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 font-heading text-[1.05rem] font-semibold tracking-[-0.02em]", className)}>
      <svg viewBox="0 0 32 32" className="size-6" aria-hidden>
        <rect width="32" height="32" rx="7" fill="var(--primary)" />
        <path d="M8 22V17M14 22V13M20 22V9" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" />
        <circle cx="25" cy="8.5" r="2.2" fill="#f2b33d" />
      </svg>
      GrowthOS
    </span>
  );
}
