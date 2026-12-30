import type { Stage } from "./format";

export type Org = { id: string; name: string; slug: string; mode: "demo" | "live"; industry: string; role: string; onboarded: boolean };
export type Me = { user: { id: string; name: string; email: string }; orgs: Org[]; org: Org | null; permissions: string[] };
export type Industry = { key: string; label: string; segments: { key: string; label: string; kind: "b2b" | "b2c" }[]; appointment: string; capabilities: string[]; estimator: string | null };

export type Settings = {
  org: { id: string; name: string; slug: string; mode: "demo" | "live"; industry: string; timezone: string; automation_paused: boolean; widget_key: string; demo_clock_days: number };
  now: string; industry_label: string; monthly_budget: string; monthly_api_limit: string; budget_committed: string; budget_spent: string; api_spent: string; run_cost_limit: number; email_daily_cap: number;
  auto_follow_up: boolean; auto_pause: boolean; auto_pause_min_spend: number; qualify_at: number; retention_days: number; postal_address: string;
  hours: { days: number[]; start: string; end: string; notice_hours: number; horizon_days: number }; scoring: Record<"b2b" | "b2c", Record<string, number>>; scoring_labels: Record<string, string>;
  assumptions: Record<string, number> | null; embed_url: string; web_url: string;
};

export type Money = { limit: string; committed: string; spent: string; api_limit: string; api_spent: string };
export type Bucket = { leads: number; qualified: number; appointments: number; won: number; revenue: number; spend: number; cost_per_qualified: number | null; acquisition_cost: number | null; roas: number | null; enough_data: boolean };
export type Totals = Bucket & { inbound: number; emails_sent: number; email_replies: number; discovered: number; ad_revenue: number };
export type Daily = { day: string; spend: number; leads: number; qualified: number };

export type Recommendation = {
  id: string; kind: string; title: string; rationale: string; evidence: { label: string; value: string }[]; data_quality: "sufficient" | "limited";
  action: { type?: string; label?: string; href?: string; objective?: string; amount?: number }; status: string; created_at: string;
};

export type PageContent = { headline: string; subheadline: string; meta_description: string; sections: { heading: string; body: string }[]; faqs: { question: string; answer: string }[]; cta: string; show_estimator: boolean };
export type LandingPage = { id: string; slug: string; title: string; kind: string; language: "en" | "ta"; status: "draft" | "published" | "archived"; views: number; content: PageContent; url: string; enquiries: number; published_at: string | null };

export type Approval = {
  id: string; kind: string; title: string; summary: string; subject_type: "campaign" | "landing_page" | "organization" | "schedule"; subject_id: string; amount: string; status: string; run_id: string | null; requested_by: string;
  decided_at: string | null; decision_note: string; created_at: string; result: { error?: string; url?: string; note?: string; queued?: number };
  payload: { channel?: string; posts?: PlannedPost[]; content?: Record<string, unknown>; audience?: Audience; daily_budget?: string; budget_total?: string; messages?: { to: string; subject: string; body: string }[]; title?: string; landing_page_id?: string | null };
};
export type Audience = { days?: number; send_at?: string; same_words?: boolean; areas?: string[]; audiences?: { name: string; areas: string[]; unknown?: string[]; age_min: number; age_max: number }[]; geo?: { points?: unknown[] }; [k: string]: unknown };

export type RunEvent = { seq: number; type: string; title: string; detail: string; data: Record<string, unknown>; created_at: string };
export type Strategy = { summary?: string; focus_segments?: string[]; focus_areas?: string[]; channels?: { channel: string; segment: string; budget: number; why: string }[]; messages?: string[]; success_measures?: string[]; risks?: string[] };
export type Run = {
  id: string; objective: string; status: "queued" | "running" | "waiting_approval" | "completed" | "failed" | "cancelled"; provider: string; plan: { title: string; status: string }[]; strategy: Strategy; summary: string;
  outcome: Record<string, number>; error: string; iterations: number; max_iterations: number; cost: string; cost_limit: string; tokens_in: number; tokens_out: number; cancel_requested: boolean;
  created_at: string; started_at: string | null; finished_at: string | null;
};
export type RunDetail = Run & {
  events: RunEvent[]; tools: { id: string; name: string; status: string; attempts: number; duration_ms: number; cost: string; created_at: string }[]; approvals: Approval[];
  opportunities: { id: string; name: string; category: string; locality: string; score: number; confidence: number; stage: string; explanation: string }[]; recommendations: Recommendation[];
};

export type Lead = {
  id: string; type: "b2b" | "b2c"; name: string; category: string; stage: Stage; score: number; confidence: number; intent: "none" | "engaged" | "stated"; email: string | null; email_status: string; phone: string | null;
  website: string | null; locality: string; city: string; source: string; campaign_id: string | null; owner_id: string | null; deal_value: string; tags: string[]; timeline: string; language: string;
  created_at: string; updated_at: string; next_action: string; channel: string; explanation: string; missing: string[];
};
export type Appointment = { id: string; lead_id: string; kind: string; starts_at: string; ends_at: string; status: string; notes: string; calendar_status: string; booked_by: string; lead?: string; phone?: string | null; locality?: string };
export type LeadDetail = Lead & {
  address: string; attributes: Record<string, string | number | boolean>; lost_reason: string; estimate: { kw?: number; yearly_saving?: number; payback_years?: number } | null;
  score_detail: { factors?: { key: string; label: string; weight: number; value: number | null; reason: string }[]; missing?: string[]; channel?: string; next_action?: string; explanation?: string; explained_by?: string; intent_note?: string };
  campaign: { id: string; name: string; channel: string } | null;
  contacts: { id: string; name: string; role: string; email: string | null; email_status: string; phone: string | null; source: string; source_url: string | null; confidence: number; retrieved_at: string }[];
  evidence: { id: string; kind: string; claim: string; source: string; source_url: string | null; confidence: number; verification: string; retrieved_at: string }[];
  history: { id: string; type: string; title: string; body: string; actor: string; at: string }[];
  conversations: { id: string; channel: string; status: string; subject: string; last_message_at: string }[]; appointments: Appointment[];
  follow_ups: { id: string; channel: string; step: number; body: string; due_at: string; status: string; reason: string }[];
  consents: { channel: string; status: string; source: string; at: string }[]; suppressed: { channel: string; reason: string; created_at: string }[];
};

export type Stats = Bucket & { id: string; impressions: number; clicks: number };
export type Campaign = {
  id: string; name: string; channel: string; segment: string; status: string; rationale: string; audience: Audience; budget_total: string; daily_budget: string; landing_page_id: string | null; experiment_id: string | null;
  variant: string; provider_ref: string | null; provider_confirmed_at: string | null; simulated: boolean; last_error: string; run_id: string | null; started_at: string | null; ended_at: string | null; created_at: string; stats: Stats | null;
};
export type Experiment = {
  id: string; name: string; hypothesis: string; dimension: string; status: string; min_sample: number; verdict: { ready: boolean; text: string; winner?: string };
  results: { variant: string; campaign_id: string; name: string; clicks: number; qualified: number; rate: number | null; status: string }[];
};
export type CampaignDetail = Campaign & {
  content: Record<string, unknown>; page: LandingPage | null; daily: { day: string; impressions: number; clicks: number; spend: string }[];
  messages: { id: string; lead_id: string; lead: string; to_address: string; subject: string; body: string; status: string; error: string; at: string }[];
  leads: { id: string; name: string; locality: string; stage: string; score: number; created_at: string }[]; approvals: Approval[]; posts: SocialPost[]; ad_sets: AdSet[]; changes: AdChange[]; referral_links: { id: string; code: string; clicks: number; referrer: string | null; url: string }[];
};

export type EstimatorField = { key: string; label: string; label_ta: string; type: "number" | "select"; unit: string; required: boolean; default: number | null; options: string[] };
export type Estimator = { title: string; fields: EstimatorField[] };
export type EstimateResult = { headline: string; figures: { label: string; value: string }[]; assumptions: { label: string; value: string }[]; missing: string[]; disclaimer: string };

export type PlannedPost = { id: string; platform: string; format: string; text: string; media_id: string | null; media_job?: string; alt_text: string; at: string };
/** An order for an AI picture or video. */
export type MediaJob = { id: string; kind: "image" | "video"; seconds: number; status: "queued" | "making" | "done" | "failed"; error: string; ordered_at: string };
export type PostMetrics = { reach?: number; views?: number; engagements?: number; likes?: number; comments?: number; shares?: number; saves?: number; clicks?: number };
export type SocialPost = {
  id: string; campaign_id: string; plan: string; plan_status: string; timing: "" | "now" | "fixed" | "auto"; platform: "facebook" | "instagram"; format: "image" | "reel"; status: string; caption: string; hashtags: string[]; design: Record<string, unknown>; alt_text: string;
  media_id: string | null; media_job_id: string | null; scheduled_at: string; published_at: string | null; permalink: string; error: string; metrics: PostMetrics; simulated: boolean;
};
type AdNumbers = { impressions: number; clicks: number; engagements: number; reach: number; spend: number; leads: number; qualified: number; won: number; revenue: number; ctr: number | null; cost_per_lead: number | null };
export type AdSet = AdNumbers & { id: string; name: string; status: string; budget: number; areas: string[]; age_min: number; age_max: number; ads: (AdNumbers & { id: string; name: string; status: string; media_id: string; headline: string; text: string })[] };
export type AdChange = { id: string; kind: string; title: string; reason: string; evidence: { label: string; value: string }[]; amount: number | string; at: string; campaign_id?: string; campaign?: string };
type SocialSums = { reach: number; engagements: number; leads: number; qualified: number; conversions: number; revenue: number; spend: number; cost_per_lead: number | null; acquisition_cost: number | null; roi: number | null };
export type SocialResults = {
  days: number; since: string; totals: SocialSums; paid: SocialSums & { clicks: number; impressions: number }; organic: SocialSums & { posts: number; measured: number };
  daily: { day: string; organic_reach: number; paid_reach: number; engagements: number; leads: number; spend: number }[];
  best_posts: { id: string; platform: string; format: string; caption: string; media_id: string | null; permalink: string; published_at: string; metrics: PostMetrics }[];
  campaigns: { id: string; name: string; status: string; budget: number; started_at: string | null; last_error: string; period_spend: number; audiences: AdSet[] }[]; changes: AdChange[];
};
export type Policy = {
  enabled: boolean; publish: "ask" | "auto"; posts_per_week: number; reels: boolean; platforms: ("facebook" | "instagram")[]; pause_ads: boolean; shift_budget: boolean; scale: boolean; scale_limit: string; scale_step: number;
  target_cpl: string | null; draft_campaigns: boolean;
};
export type SocialOverview = {
  connection: {
    demo: boolean; connected: boolean; sign_in_available: boolean; page: string; instagram: string; ad_account: string; lead_form_id: string; expires_at: string | null; expires_soon: boolean; problems: string[];
    choosing: { pages: { id: string; name: string; instagram_id: string; instagram_name: string }[]; ad_accounts: { id: string; name: string; currency: string }[]; missing: Partial<Record<"publish" | "instagram" | "ads", string[]>> } | null;
  };
  policy: Policy; policy_text: string; in_force: boolean; paused: boolean; added_this_month: string; budget: { limit: string; committed: string };
  ai_media: { demo: boolean; connected: boolean; pictures: boolean; videos: boolean; picture_cost: number; second_cost: number };
  brand: { name: string; primary: string; accent: string; handle: string; logo_id: string }; photos: { id: string; name: string; width: number; height: number; created_at: string }[];
};

export type EmailDraft = {
  id: string; name: string; status: "draft" | "pending_approval" | "failed"; content: { subject: string; body: string; follow_ups?: { after_days: number; subject: string; body: string }[] }; last_error: string; simulated: boolean;
  request: string; who: string; send_at: string | null; same_words: boolean; own_words: boolean; left_out: { reason: string; count: number }[]; every_days: number; repeating: boolean; can_repeat: boolean; note: string;
  approval: { id: string; summary: string } | null; messages: { id: string; lead_id: string; lead: string; to_address: string; subject: string; body: string; follow_ups: string[] }[];
};
export type EmailResult = {
  id: string; name: string; who: string; status: string; progress: string; send_at: string | null; started_at: string; last_error: string; simulated: boolean; sent: number; queued: number; failed: number; bounced: number; replied: number;
  follow_ups: number; interested: number; opted_out: number; visits: number;
};
export type EmailRepeat = { id: string; every_days: number; enabled: boolean; auto_send: boolean; max_emails: number; next_run_at: string; request: string; last: { status: string; summary: string; error: string; finished_at: string | null } | null };
export type EmailOverview = {
  connected: boolean; from_email: string; paused: boolean; daily_cap: number; sent_today: number;
  run: { id: string; objective: string; status: string; summary: string; error: string; working: boolean; repeated: boolean; steps: { seq: number; type: string; title: string; detail: string }[] } | null;
  waiting: EmailDraft[]; campaigns: EmailResult[]; ideas: { key: string; title: string; request: string; people: number }[]; repeats: EmailRepeat[]; unread: number;
  people: { can_email: number; no_address: number; not_agreed: number; opted_out: number };
};
