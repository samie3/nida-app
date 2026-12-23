"use client";
import { useTranslations } from "next-intl";
import { ApiError } from "./api";

/** Where to fix an API error (deep link) and the button text key in messages "fix.*". */
export const ERROR_FIXES: Record<string, { href: string; label: string }> = {
  no_ai_provider: { href: "/integrations", label: "addKey" },
  no_key_for_provider: { href: "/integrations", label: "addKey" },
  provider_rejected: { href: "/integrations", label: "checkKeys" },
  no_voice_provider: { href: "/integrations", label: "addKey" },
  invalid_key: { href: "/integrations", label: "checkKeys" },
  no_lines: { href: "/phones?open=add", label: "addSim" },
  line_busy: { href: "/phones", label: "openPhones" },
  no_callable_leads: { href: "/leads?consent=false", label: "reviewLeads" },
  calls_paused: { href: "/", label: "resumeCalls" },
  outside_hours: { href: "/settings?tab=calls", label: "callHours" },
  day_off: { href: "/settings?tab=calls", label: "callHours" },
  prayer: { href: "/settings?tab=calls", label: "callHours" },
  dnc: { href: "/settings?tab=calls#compliance", label: "openDnc" },
  plan_limit_reached: { href: "/billing", label: "upgrade" },
  subscription_inactive: { href: "/billing", label: "billing" },
  google_not_connected: { href: "/integrations?tab=google", label: "connectGoogle" },
  google_reconnect_needed: { href: "/integrations?tab=google", label: "connectGoogle" },
  google_reconnect_for_export: { href: "/integrations?tab=google", label: "connectGoogle" },
  google_feature_off: { href: "/integrations?tab=google", label: "connectGoogle" },
  channel_not_configured: { href: "/integrations?tab=channels", label: "setupChannel" },
  provider_not_available: { href: "/integrations?tab=channels", label: "setupChannel" },
  wa_qr_not_linked: { href: "/integrations?tab=channels#wa-qr", label: "setupChannel" },
  agent_required: { href: "/agent-studio?open=new", label: "createAgent" },
  social_keys_missing: { href: "/social?tab=accounts#social-keys", label: "socialKeys" },
  social_x_access_level: { href: "/social?tab=accounts#social-keys-x", label: "socialKeys" },
  social_reconnect_needed: { href: "/social?tab=accounts", label: "socialAccounts" },
  social_not_connected: { href: "/social?tab=accounts", label: "socialAccounts" },
  social_ai_unavailable: { href: "/integrations", label: "addKey" },
};

export type ErrorFix = { href: string; label: string };
// Message text -> fix, filled by useErrorText() so toast(errorText(e), "error") gets a fix button for free.
const fixByMessage = new Map<string, ErrorFix>();
export const fixForMessage = (message: string): ErrorFix | undefined => fixByMessage.get(message);

export function errorCode(err: unknown): string {
  if (err instanceof ApiError && err.status === 403) return "insufficient_role";
  return err instanceof ApiError ? (typeof err.detail === "string" ? err.detail : "error") : "error";
}

/** Turn an API error code into friendly, translated microcopy (and remember where it is fixed). */
export function useErrorText() {
  const t = useTranslations("errors");
  const tf = useTranslations("fix");
  return (err: unknown) => {
    const code = errorCode(err);
    const text = t.has(code) ? t(code) : t("generic");
    const fix = ERROR_FIXES[code];
    if (fix) fixByMessage.set(text, { href: fix.href, label: tf(fix.label) });
    return text;
  };
}
