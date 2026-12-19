/** Shapes returned by the Phase 4 `/smart/*` API. */

export type SmartSettings = {
  best_time_enabled: boolean;
  best_time_min_samples: number;
  best_time_max_defer_hours: number;
  referral_enabled: boolean;
  referral_text_ar: string;
  referral_text_en: string;
  hijri_dates: boolean;
  enrichment_enabled: boolean;
  enrichment_providers: ("company" | "website")[];
  enrichment_retention_days: number;
  shadow_enabled: boolean;
  voice_rules: VoiceRule[];
  dialect_voices: Partial<Record<Dialect, string>>;
  nightly_sparring: boolean;
  weekly_coaching: boolean;
  telecom_sar_per_minute: number;
  usd_to_sar: number;
  latency_target_ms: number;
};

export type Dialect = "najdi" | "hijazi" | "gulf" | "egyptian" | "levantine";
export const DIALECTS: Dialect[] = ["najdi", "hijazi", "gulf", "egyptian", "levantine"];
export type RuleField = "gender" | "dialect" | "city" | "language" | "tag";
export type VoiceRule = { field: RuleField; equals: string; voice_id: string };

export type Overview = {
  settings: SmartSettings;
  ab_running: number;
  ab_decided: number;
  reactivation_rules: number;
  researched: number;
  sparring_avg: number | null;
  sparring_count: number;
  coaching_pending: number;
  coaching_latest: string | null;
  shadow_week: number;
  latency: { p50_ms: number | null; p95_ms: number | null; target_ms: number; turns: number; meets_target: boolean };
  cost: { total_sar: number; per_call_sar: number | null; per_meeting_sar: number | null; calls: number; meetings: number };
  best_time_samples: number;
};

export type HeatCell = { calls: number; answered: number; rate: number | null };
export type BestTime = {
  samples: number;
  overall_rate: number | null;
  best_hours: number[];
  grid: HeatCell[][];
  learning: boolean;
  min_samples: number;
};

export type Variant = { key: "A" | "B"; agent_id: string; version: number | null; label: string };
export type VariantStats = Variant & { leads: number; calls: number; reached: number; converted: number; rate: number | null };
export type AbTest = {
  id: string;
  campaign_id: string;
  campaign_name: string;
  name: string;
  status: "running" | "decided" | "stopped";
  variants: Variant[];
  goal_outcomes: string[];
  auto_winner: boolean;
  apply_winner: boolean;
  min_per_variant: number;
  confidence: number;
  winner: "A" | "B" | null;
  decided_by: "auto" | "user" | null;
  decided_at: string | null;
  created_at: string;
  stats: {
    variants: VariantStats[];
    p_value: number | null;
    leader: "A" | "B" | null;
    enough_data: boolean;
    significant: boolean;
    winner: string | null;
  };
};

export type Rule = {
  id: string;
  name: string;
  enabled: boolean;
  every_days: number;
  stage_ids: string[];
  tag_ids: string[];
  agent_id: string | null;
  purpose: "promo" | "service" | "reminder";
  reason: string;
  max_per_run: number;
  campaign_id: string | null;
  campaign_status: string | null;
  last_run_at: string | null;
  last_stats: { added?: number; reopened?: number; blocked?: number; already_queued?: number };
  eligible_now: number;
};

export type Research = {
  status: "none" | "pending" | "done" | "skipped" | "failed";
  summary?: string;
  hooks?: string[];
  data?: { company?: string; category?: string; size_hint?: string; website?: string; mode?: string };
  sources?: { provider: string; url: string; fetched_at: string }[];
  skip_reason?: string | null;
  error?: string | null;
  fetched_at?: string | null;
  expires_at?: string | null;
};

export type Persona = { key: string; name: string; brief: string; difficulty: number };
export type Turn = { role: "customer" | "agent"; text: string };
export type Sparring = {
  id: string;
  mode: "auto" | "human";
  agent_id: string | null;
  agent_version: number | null;
  persona: Persona;
  language: "ar" | "en";
  status: "running" | "scored" | "failed";
  transcript: Turn[];
  score: number | null;
  scores: Record<string, number>;
  feedback: { summary?: string; strengths?: string[]; improvements?: string[] };
  error: string | null;
  source: "user" | "nightly";
  created_at: string;
};

export type Suggestion = {
  id: string;
  kind: "objection" | "instruction";
  objection: string;
  answer: string;
  text: string;
  reason: string;
  status: "pending" | "accepted" | "dismissed";
  applied_version: number | null;
};
export type Coaching = {
  id: string;
  agent_id: string | null;
  period_start: string;
  period_end: string;
  mode: "ai" | "basic";
  stats: { calls: number; reached: number; won: number; lost: number; answer_rate: number | null };
  lost_reasons: { reason: string; count: number; example: string }[];
  suggestions: Suggestion[];
  summary: string;
  source: "weekly" | "user";
  created_at: string;
};

export type ShadowRow = {
  id: string;
  turn_index: number;
  customer_text: string;
  human_reply: string;
  suggestion: string;
  source: "live" | "review";
  created_at: string;
};
export type ShadowCall = { call_id: string; suggestions: number; last_at: string; remote_number: string; direction: string };

export type Costs = {
  days: number;
  calls: number;
  minutes: number;
  ai_sar: number;
  phone_sar: number;
  total_sar: number;
  meetings: number;
  per_call_sar: number | null;
  per_meeting_sar: number | null;
  all_ai_sar: number;
  campaigns: {
    campaign_id: string | null;
    name: string;
    calls: number;
    minutes: number;
    ai_sar: number;
    phone_sar: number;
    total_sar: number;
    meetings: number;
    per_call_sar: number | null;
    per_meeting_sar: number | null;
  }[];
  telecom_sar_per_minute: number;
  usd_to_sar: number;
};

export type Latency = {
  days: number;
  target_ms: number;
  calls: number;
  turns: number;
  p50_ms: number | null;
  p95_ms: number | null;
  under_target: number | null;
  meets_target: boolean;
  by_mode: Record<string, { p50_ms: number | null; p95_ms: number | null; turns: number }>;
  by_day: { day: string; p50_ms: number | null; p95_ms: number | null; turns: number }[];
  slowest: { call_id: string; p95_ms: number | null; p50_ms: number | null; mode: string; provider: string; turns: number; at: string }[];
};

export type AgentLite = { id: string; name: string; version: number; dialect_mirror?: boolean };
export type VoiceLite = { id: string; name: string; provider: string; provider_voice_id: string };
export type CampaignLite = { id: string; name: string; status: string };
