"use client";
import type { LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import type { SmartSettings } from "./types";

/** Load + patch the org's smart settings (one row per company). */
export function useSmartSettings() {
  const q = useApi<SmartSettings>("/smart/settings");
  const toast = useToast();
  const errText = useErrorText();
  const t = useTranslations("smart.common");
  const [saving, setSaving] = React.useState<string | null>(null);
  const patch = React.useCallback(
    async (data: Partial<SmartSettings>, quiet = false) => {
      const key = Object.keys(data).join(",");
      setSaving(key);
      try {
        const next = await api<SmartSettings>("/smart/settings", { method: "PATCH", body: data });
        q.setData(next);
        if (!quiet) toast(t("saved"));
        return true;
      } catch (e) {
        toast(errText(e), "error");
        return false;
      } finally {
        setSaving(null);
      }
    },
    [q, toast, errText, t],
  );
  return { ...q, patch, saving };
}

/** A big number with a label (Apple-style stat tile). */
export function Stat({
  label,
  value,
  hint,
  tone = "neutral",
  icon: Icon,
  className,
}: {
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  tone?: "neutral" | "good" | "bad" | "accent";
  icon?: LucideIcon;
  className?: string;
}) {
  return (
    <Card className={cn("flex flex-col gap-2 p-4 sm:p-5", className)}>
      <div className="flex items-center gap-2 text-xs font-medium text-muted">
        {Icon && <Icon className="size-4" aria-hidden />}
        <span>{label}</span>
      </div>
      <div
        className={cn(
          "text-2xl font-semibold tracking-tight tabular",
          tone === "good" && "text-success",
          tone === "bad" && "text-danger",
          tone === "accent" && "text-accent",
        )}
      >
        {value}
      </div>
      {hint && <div className="text-xs text-subtle">{hint}</div>}
    </Card>
  );
}

/** A titled settings card with an optional on/off switch in its header. */
export function Section({
  icon: Icon,
  title,
  description,
  checked,
  onToggle,
  disabled,
  children,
  aside,
}: {
  icon: LucideIcon;
  title: string;
  description?: string;
  checked?: boolean;
  onToggle?: (v: boolean) => void;
  disabled?: boolean;
  children?: React.ReactNode;
  aside?: React.ReactNode;
}) {
  return (
    <Card className="flex flex-col gap-4 p-5 sm:p-6 animate-slide-up">
      <div className="flex items-start gap-3">
        <div className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
          <Icon className="size-5" aria-hidden />
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold tracking-tight">{title}</h3>
          {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
        </div>
        {aside}
        {onToggle && <Switch checked={!!checked} onChange={onToggle} disabled={disabled} label={title} />}
      </div>
      {children}
    </Card>
  );
}

/** "820 ms" / "1.4 s" in the user's numerals. */
export function useMs() {
  const t = useTranslations("smart.meters");
  const f = useFormat();
  return (ms: number | null | undefined) => {
    if (ms === null || ms === undefined) return "—";
    if (ms < 1000) return t("ms", { n: f.number(ms) });
    return t("s", { n: f.number(Math.round(ms / 100) / 10) });
  };
}

export function LoadError({ onRetry }: { onRetry: () => void }) {
  const t = useTranslations("smart.common");
  return (
    <Card className="flex flex-col items-center gap-3 p-8 text-center">
      <p className="text-sm text-muted">{t("loadError")}</p>
      <button className="text-sm font-medium text-accent hover:underline" onClick={onRetry}>
        {t("retry")}
      </button>
    </Card>
  );
}

/** Horizontal bar 0..1 used across the screen. */
export function Bar({ value, tone = "accent" }: { value: number; tone?: "accent" | "success" | "warning" | "danger" }) {
  const pct = Math.max(0, Math.min(1, value)) * 100;
  return (
    <div className="h-2 overflow-hidden rounded-full bg-surface-muted">
      <div
        className={cn(
          "h-full rounded-full transition-all duration-700",
          tone === "accent" && "bg-accent",
          tone === "success" && "bg-success",
          tone === "warning" && "bg-warning",
          tone === "danger" && "bg-danger",
        )}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
