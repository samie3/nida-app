"use client";
import { CircleCheck, Clock, Moon, OctagonX, PhoneIncoming, PhoneOutgoing } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useOrgTimeZone } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { cn } from "@/lib/utils";
import type { CallStatus, OrgCallStatus } from "./types";

type Tone = "neutral" | "accent" | "success" | "warning" | "danger";

const STATUS_TONE: Record<CallStatus, Tone> = {
  queued: "neutral",
  dialing: "accent",
  ringing: "accent",
  in_progress: "success",
  completed: "success",
  no_answer: "neutral",
  busy: "warning",
  voicemail: "neutral",
  failed: "danger",
  canceled: "neutral",
};

export function CallStatusBadge({ status, compact }: { status: CallStatus; compact?: boolean }) {
  const t = useTranslations("calls.status");
  const live = status === "in_progress" || status === "ringing" || status === "dialing";
  const label = t.has(status) ? t(status) : status;
  return (
    <Badge tone={STATUS_TONE[status] ?? "neutral"} icon={statusIcon(status)} compact={compact} className={live ? "animate-pulse" : undefined}>
      {label}
    </Badge>
  );
}

const OUTCOME_TONE: Record<string, Tone> = {
  interested: "success",
  meeting: "success",
  callback: "accent",
  not_interested: "neutral",
  opt_out: "danger",
  wrong_number: "warning",
};

/** AI outcome ("interested"...) or, for leads, the last call result ("no_answer", "answered"...). */
export function OutcomeBadge({ outcome, compact }: { outcome: string | null; compact?: boolean }) {
  const t = useTranslations("calls");
  if (!outcome) return null;
  const label = t.has(`outcome.${outcome}`)
    ? t(`outcome.${outcome}`)
    : t.has(`status.${outcome}`)
      ? t(`status.${outcome}`)
      : outcome === "answered"
        ? t("todayAnswered")
        : outcome;
  return (
    <Badge tone={OUTCOME_TONE[outcome] ?? (outcome === "failed" ? "danger" : "neutral")} icon={statusIcon(outcome)} compact={compact}>
      {label}
    </Badge>
  );
}

export function DirectionIcon({ direction, className }: { direction: "in" | "out"; className?: string }) {
  const t = useTranslations("calls.direction");
  const Icon = direction === "in" ? PhoneIncoming : PhoneOutgoing;
  return <Icon className={cn("size-4 text-muted", className)} aria-label={t(direction)} />;
}

/** 75 -> "1:15" (with Arabic digits in Arabic). */
export function useDuration() {
  const locale = useLocale();
  return React.useCallback(
    (sec: number) => {
      const s = Math.max(0, Math.round(sec || 0));
      const nf = new Intl.NumberFormat(locale === "ar" ? "ar-SA" : "en-GB", { minimumIntegerDigits: 2 });
      const n1 = new Intl.NumberFormat(locale === "ar" ? "ar-SA" : "en-GB");
      const h = Math.floor(s / 3600);
      const m = Math.floor((s % 3600) / 60);
      const r = s % 60;
      return h ? `${n1.format(h)}:${nf.format(m)}:${nf.format(r)}` : `${n1.format(m)}:${nf.format(r)}`;
    },
    [locale],
  );
}

/** "14:05" in the company's time zone. */
export function useClock() {
  const locale = useLocale();
  const timeZone = useOrgTimeZone();
  return React.useMemo(() => {
    const f = new Intl.DateTimeFormat(locale === "ar" ? "ar-SA" : "en-GB", {
      hour: "numeric",
      minute: "2-digit",
      timeZone,
      calendar: "gregory",
    });
    return (iso: string) => f.format(new Date(iso));
  }, [locale, timeZone]);
}

/** Can the AI call right now, and if not, why and until when. */
export function CallingBanner({ status, className }: { status: OrgCallStatus | null | undefined; className?: string }) {
  const t = useTranslations("calling");
  const th = useTranslations("home");
  const clock = useClock();
  if (!status) return null;
  let tone = "bg-success-soft text-success";
  let Icon = CircleCheck;
  let text = t("ok");
  if (status.paused) {
    tone = "bg-danger-soft text-danger";
    Icon = OctagonX;
    text = th("pausedBanner", { by: status.paused_by ?? "—" });
  } else if (!status.can_call_now) {
    tone = "bg-warning-soft text-warning";
    Icon = status.reason === "prayer" ? Moon : Clock;
    const prayer = status.detail?.prayer;
    text =
      status.reason === "prayer"
        ? t("prayer", { prayer: prayer && t.has(`prayers.${prayer}`) ? t(`prayers.${prayer}`) : (prayer ?? "") })
        : t.has(status.reason)
          ? t(status.reason)
          : status.reason;
    if (status.until) text += ` · ${t("until", { time: clock(status.until) })}`;
  }
  return (
    <div role="status" className={cn("flex items-center gap-2.5 rounded-2xl px-4 py-3 text-sm font-medium", tone, className)}>
      <Icon className="size-4 shrink-0" aria-hidden />
      <span>{text}</span>
    </div>
  );
}

/** Four bars, like a phone. signal = 0..100 or null (unknown). */
export function SignalBars({ signal, label }: { signal: number | null; label: string }) {
  const bars = signal === null ? 0 : signal >= 75 ? 4 : signal >= 50 ? 3 : signal >= 25 ? 2 : signal > 0 ? 1 : 0;
  return (
    <span className="inline-flex items-end gap-[3px]" role="img" aria-label={`${label}: ${signal ?? "—"}%`} dir="ltr">
      {[1, 2, 3, 4].map((b) => (
        <span
          key={b}
          className={cn("w-[5px] rounded-sm transition-colors", b <= bars ? (bars <= 1 ? "bg-danger" : bars === 2 ? "bg-warning" : "bg-success") : "bg-border-strong")}
          style={{ height: 4 + b * 4 }}
        />
      ))}
    </span>
  );
}

/** Re-run a callback every `ms` while the tab is visible. */
export function usePoll(fn: () => void, ms: number, enabled = true) {
  const ref = React.useRef(fn);
  React.useEffect(() => {
    ref.current = fn;
  }, [fn]);
  React.useEffect(() => {
    if (!enabled) return;
    const id = setInterval(() => {
      if (document.visibilityState === "visible") ref.current();
    }, ms);
    return () => clearInterval(id);
  }, [ms, enabled]);
}

/** Current time, refreshed every `ms` (for "in call for 1:23" counters and "pause active now"). */
export function useNow(ms = 1000) {
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}
