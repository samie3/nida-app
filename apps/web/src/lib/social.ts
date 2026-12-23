/** Social DMs & auto-commenting: shared types and small pure helpers (tested in tests/social.test.ts). */

export type SocialPlatform = "instagram" | "tiktok" | "x";
export type AnyPlatform = SocialPlatform | "whatsapp";
export const SOCIAL_PLATFORMS: SocialPlatform[] = ["instagram", "x", "tiktok"];
export const ALL_PLATFORMS: AnyPlatform[] = ["instagram", "x", "tiktok", "whatsapp"];

export type Capabilities = { dm: boolean; comments: boolean };

export type SocialAccount = {
  platform: AnyPlatform;
  status: "connected" | "not_connected" | "error";
  handle: string;
  via: "api" | "qr" | "cloud" | "";
  keys_ready: boolean;
  keys_source: "company" | "platform" | "";
  app_id: string;
  has_secret?: boolean;
  last_error: string | null;
  connected_at: string | null;
  capabilities: Capabilities;
  redirect_uri: string;
};

export type SocialSettings = {
  dm_auto_reply: Record<AnyPlatform, boolean>;
  auto_comment: Record<AnyPlatform, boolean>;
  paused: boolean;
  daily_cap: number;
  hard_max: number;
  sent_today: number;
  webhook_url: string;
  webhook_verify_token: string;
};

export type SocialOverview = { accounts: SocialAccount[]; settings: SocialSettings };

export type SocialConversation = {
  contact_id: string;
  name: string;
  phone: string | null;
  channel: AnyPlatform | null;
  last_body: string;
  last_direction: "in" | "out" | null;
  last_at: string | null;
  unread: number;
};

export type SocialMessage = {
  id: string;
  channel: AnyPlatform;
  direction: "in" | "out";
  status: string;
  body: string;
  error: string | null;
  sent_by: string;
  created_at: string;
};

export type SocialThread = {
  contact: { id: string; name: string; phone: string | null; opted_out: boolean };
  handles: Partial<Record<AnyPlatform, string>>;
  channels: AnyPlatform[];
  messages: SocialMessage[];
};

export type CommentRule = {
  id: string;
  platform: SocialPlatform;
  name: string;
  enabled: boolean;
  keywords: string[];
  reply_mode: "template" | "ai";
  template: string;
  daily_cap: number;
  quiet_start: string;
  quiet_end: string;
};

export type ActionLogRow = {
  id: string;
  platform: AnyPlatform;
  kind: "dm_reply" | "comment_reply";
  auto: boolean;
  author: string;
  incoming: string;
  text: string;
  status: "sent" | "skipped" | "failed";
  reason: string;
  created_at: string;
};

export const SOCIAL_CHANNELS = ["instagram", "tiktok", "x"] as const;
export const isSocialChannel = (c: string): c is SocialPlatform => (SOCIAL_CHANNELS as readonly string[]).includes(c);

/** Keywords from "a, b، c" or new lines: trimmed, unique, at most 30 (same rules as the API). */
export function parseKeywords(raw: string): string[] {
  const out: string[] = [];
  for (const k of raw.split(/[,،\n]/)) {
    const v = k.trim().slice(0, 60);
    if (v && !out.includes(v)) out.push(v);
  }
  return out.slice(0, 30);
}

/** The exact settings field where a platform's missing app keys are entered. */
export const keysHref = (p: SocialPlatform) => `/social?tab=accounts#social-keys-${p}`;

/** What the account card should offer next. */
export function nextStep(a: SocialAccount): "whatsapp" | "keys" | "connect" | "reconnect" | "ready" {
  if (a.platform === "whatsapp") return a.status === "connected" ? "ready" : "whatsapp";
  if (a.status === "connected") return "ready";
  if (!a.keys_ready) return "keys";
  return a.status === "error" ? "reconnect" : "connect";
}

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
/** Quiet hours are both empty (none) or both HH:MM and different. */
export function quietValid(start: string, end: string): boolean {
  if (!start && !end) return true;
  return HHMM.test(start) && HHMM.test(end) && start !== end;
}

/** True when no platform has DM auto-reply or auto-comment switched on. */
export function allOff(s: Pick<SocialSettings, "dm_auto_reply" | "auto_comment">): boolean {
  return ![...Object.values(s.dm_auto_reply), ...Object.values(s.auto_comment)].some(Boolean);
}

/** Log reasons we have a label for; anything else reads as "other". */
export const KNOWN_REASONS = [
  "paused", "switched_off", "unsupported", "quiet_hours", "daily_cap", "rule_cap", "rate_limited", "opted_out",
  "ai_unavailable", "not_connected", "empty_template", "reconnect_needed", "x_access_level", "no_permission",
  "platform_error", "no_recipient", "timeout", "unreachable",
] as const;
export const reasonKey = (r: string) => ((KNOWN_REASONS as readonly string[]).includes(r) ? r : "other");
