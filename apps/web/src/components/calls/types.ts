/** Phase 2 API shapes (services/api/app/routers/{calls,campaigns,lines,compliance}.py). */

export type CallStatus =
  | "queued"
  | "dialing"
  | "ringing"
  | "in_progress"
  | "completed"
  | "no_answer"
  | "busy"
  | "voicemail"
  | "failed"
  | "canceled";

export const ACTIVE: CallStatus[] = ["queued", "dialing", "ringing", "in_progress"];

export type CallRow = {
  id: string;
  direction: "in" | "out";
  status: CallStatus;
  contact_id: string | null;
  campaign_id: string | null;
  line_id: string | null;
  remote_number: string;
  created_at: string;
  started_at: string | null;
  answered_at: string | null;
  ended_at: string | null;
  duration_seconds: number;
  end_reason: string | null;
  hangup_by: "ai" | "customer" | "system" | null;
  outcome: string | null;
  sentiment: string | null;
  summary: string;
  ai_status: string;
  has_recording: boolean;
  /** 1 = both voices mixed, 2 = stereo (customer left, AI right), 0 = none. */
  recording_channels?: number;
  contact_name: string | null;
  campaign_name: string | null;
  line_name: string | null;
};

export type CallDetail = CallRow & {
  transcript: { role: string; text: string }[];
  next_step: string;
  transferred_to: string | null;
  ai_error: string | null;
  flags: Record<string, unknown>;
};

export type CallPage = { items: CallRow[]; total: number };

export type OrgCallStatus = {
  paused: boolean;
  paused_at: string | null;
  paused_by: string | null;
  can_call_now: boolean;
  reason: string;
  until: string | null;
  detail: Record<string, string> | null;
};

export type LiveBoard = {
  calls: CallRow[];
  today: { calls: number; answered: number };
  callbacks_due: number;
  running_campaigns: number;
  status: OrgCallStatus;
};

export type Callback = {
  id: string;
  contact_id: string;
  call_id: string | null;
  campaign_id: string | null;
  due_at: string;
  requested_text: string;
  status: string;
  source: string;
  note: string;
  contact_name: string | null;
  phone: string | null;
};

export type Line = {
  id: string;
  name: string;
  box: string;
  device: string;
  phone_number: string;
  operator: string;
  enabled: boolean;
  direction: "both" | "outbound" | "inbound";
  status: "online" | "offline" | "busy" | "error" | "unknown";
  signal: number | null;
  volte: boolean | null;
  daily_cap: number;
  rest_seconds: number;
  inbound_agent_id: string | null;
  last_seen_at: string | null;
  last_error: string | null;
  calls_today: number;
  answered_today: number;
  in_call: boolean;
  health: "green" | "yellow" | "red" | "unknown";
  /** 3.9 SIM reputation: the dialer skips a resting line. */
  resting: boolean;
  rested_until: string | null;
  rest_reason: string | null;
  rest_answer_rate: number | null;
  recent_answer_rate: number | null;
  recent_calls: number;
};

/** Phones → Line protection (missed-call callback, SIM reputation, watchdog alerts). */
export type Protection = {
  missed_call_callback: boolean;
  missed_call_window_minutes: number;
  reputation_enabled: boolean;
  reputation_min_answer_rate: number;
  reputation_min_sample: number;
  reputation_window_calls: number;
  reputation_rest_hours: number;
  watchdog_alerts: boolean;
  alert_whatsapp: string[];
  alert_emails: string[];
};

export type Incident = {
  id: string;
  kind: "voice_worker_down" | "simbox_unreachable" | "simbox_silent" | "line_down" | "stuck_calls" | "sim_rested";
  target: string;
  title: string;
  status: "open" | "resolved";
  opened_at: string;
  last_bad_at: string;
  resolved_at: string | null;
  count: number;
  actions: { at: string; action: string; ok: boolean; detail?: string }[];
  detail: string;
};

export type CampaignStats = {
  total: number;
  pending: number;
  calling: number;
  done: number;
  failed: number;
  blocked: number;
  callback: number;
  canceled: number;
  calls_today: number;
  answered_today: number;
  blocked_reasons: Record<string, number>;
};

export type Purpose = "promo" | "service" | "reminder";

export type Campaign = {
  id: string;
  name: string;
  status: "draft" | "running" | "paused" | "completed" | "stopped" | "archived";
  purpose: Purpose;
  agent_id: string | null;
  reason: string;
  tag_ids: string[];
  line_ids: string[];
  days: number[];
  window_start: string;
  window_end: string;
  start_at: string | null;
  end_at: string | null;
  max_concurrent: number;
  daily_limit: number;
  max_attempts: number;
  retry_minutes: number;
  no_answer_action: "retry" | "skip";
  voicemail_action: "retry" | "hangup" | "message";
  voicemail_message: string;
  paused_reason: string | null;
  started_at: string | null;
  created_at: string;
  stats: CampaignStats;
};

export type LeadRow = {
  id: string;
  contact_id: string;
  full_name: string;
  phone: string | null;
  status: string;
  attempts: number;
  next_attempt_at: string | null;
  last_outcome: string | null;
  block_reason: string | null;
};

export type Rules = {
  allowed_start: string;
  allowed_end: string;
  allowed_days: number[];
  prayer_city: string;
  latitude: number;
  longitude: number;
  pause_before_min: number;
  pause_after_min: number;
  jumuah_before_min: number;
  jumuah_after_min: number;
  ramadan_mode: boolean;
  recording_enabled: boolean;
  recording_retention_days: number;
  recording_stereo: boolean;
  calls_paused: boolean;
  paused_at: string | null;
  paused_by: string | null;
  warnings: string[];
};

export type Today = OrgCallStatus & {
  date: string;
  timezone: string;
  prayer_pause: boolean;
  prayers: Record<string, string>;
  pauses: { name: string; start: string; end: string }[];
  allowed: { start: string; end: string };
};

export type City = { key: string; ar: string; en: string; lat: number; lng: number };
