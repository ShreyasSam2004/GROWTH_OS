export const inr = (v: number | string | null | undefined, options: { compact?: boolean } = {}) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: options.compact ? 1 : 0, notation: options.compact ? "compact" : "standard" }).format(Number(v ?? 0));

export const num = (v: number | string | null | undefined) => new Intl.NumberFormat("en-IN").format(Number(v ?? 0));

const TZ = "Asia/Kolkata";
export const day = (v: string) => new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: TZ }).format(new Date(v));
export const dayTime = (v: string) => new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: TZ }).format(new Date(v));
export const clock = (v: string) => new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", timeZone: TZ }).format(new Date(v));
export const dateKey = (v: string | Date) => new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(new Date(v));

/** To and from the value of a date and time field, always in the business's own time. */
export const toField = (v: string) => `${dateKey(v)}T${new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: TZ }).format(new Date(v))}`;
export const fromField = (v: string) => `${v}:00+05:30`;

/** Relative to `now`, which is the demo clock in demo workspaces. */
export function ago(v: string, now: string | Date = new Date()) {
  const s = (new Date(now).getTime() - new Date(v).getTime()) / 1000;
  if (s < 0) return dayTime(v);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.floor(s / 86400)} d ago`;
  return day(v);
}

export const words = (v: string) => {
  const s = v.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
};

export const CHANNEL: Record<string, string> = {
  email: "Email outreach", google_ads: "Google search ads", meta_ads: "Facebook and Instagram ads", seo: "Search content", social: "Facebook and Instagram posts", autopilot: "Standing permission", email_repeat: "Standing permission for emails",
  referral: "Referral programme", landing_page: "Landing page", direct: "Direct or not recorded", web: "Website chat", whatsapp: "WhatsApp",
};
export const channelName = (v: string) => CHANNEL[v] ?? words(v);

const SOURCE: Record<string, string> = { meta_lead_form: "Facebook or Instagram form", web_chat: "Website chat", discovery: "Found by the agent", manual: "Added by hand", import: "Imported file" };
/** Sources are either our own keys or the name of an outside provider, which is shown as it is. */
export const sourceName = (v: string) => SOURCE[v] ?? CHANNEL[v] ?? (/^[a-z_]+$/.test(v) ? words(v) : v);

export const STAGES = ["discovered", "qualified", "contacted", "interested", "appointment", "proposal", "won", "lost"] as const;
export type Stage = (typeof STAGES)[number];

export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;
