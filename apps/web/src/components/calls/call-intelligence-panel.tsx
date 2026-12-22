"use client";
import { BrainCircuit, PhoneForwarded, PhoneMissed, Settings2, ShieldAlert, Zap } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

export type CallIntelSettings = {
  instant_skip_enabled: boolean;
  fast_ring_timeout_s: number;
  instant_skip_voicemail: boolean;
  instant_skip_busy: boolean;
  one_ring_hangup_enabled: boolean;
  one_ring_duration_s: number;
  one_ring_alert_hold_s: number;
  dead_air_timeout_s: number;
  hangup_on_not_interested: boolean;
  hangup_on_offtopic_emotional: boolean;
  offtopic_strike_limit: number;
  auto_language_detect: boolean;
};

type SettingsResponse = { ok: boolean; settings: CallIntelSettings };

export function CallIntelligencePanel({
  mode = "full",
  canEdit = true,
}: {
  mode?: "compact" | "full";
  canEdit?: boolean;
}) {
  const t = useTranslations("callIntel");
  const toast = useToast();
  const [settings, setSettings] = React.useState<CallIntelSettings | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState(false);
  const [saving, setSaving] = React.useState(false);

  const load = React.useCallback(async () => {
    setError(false);
    try {
      const res = await api<SettingsResponse>("/call-intelligence/settings");
      setSettings(res.settings);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial fetch
    load();
  }, [load]);

  const patch = async (partial: Partial<CallIntelSettings>) => {
    if (!settings || !canEdit) return;
    const optimistic = { ...settings, ...partial };
    setSettings(optimistic);
    setSaving(true);
    try {
      const res = await api<SettingsResponse>("/call-intelligence/settings", {
        method: "POST",
        body: partial,
      });
      setSettings(res.settings);
      toast(t("saved"), "success");
    } catch {
      setSettings(settings);
      toast(t("saveError"), "error");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <Card className="p-4">
        <Skeleton className="h-5 w-48" />
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <Skeleton className="h-14 w-full" />
          <Skeleton className="h-14 w-full" />
          <Skeleton className="h-14 w-full" />
        </div>
      </Card>
    );
  }

  if (error || !settings) {
    return (
      <Card className="flex items-center justify-between gap-3 p-4">
        <p className="text-sm text-danger">{t("loadError")}</p>
        <Button size="sm" variant="secondary" onClick={load}>
          {t("retry")}
        </Button>
      </Card>
    );
  }

  if (mode === "compact") {
    return (
      <Card className="p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <div className="flex size-8 items-center justify-center rounded-xl bg-accent-soft text-accent">
              <BrainCircuit className="size-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold tracking-tight">{t("title")}</h2>
              <p className="text-xs text-muted">{t("compactSubtitle")}</p>
            </div>
          </div>
          <Link href="/settings?tab=calls" className={buttonVariants({ variant: "ghost", size: "sm" })}>
            <Settings2 className="size-3.5" /> {t("configureAll")}
          </Link>
        </div>

        <div className="grid gap-2.5 sm:grid-cols-3">
          <label className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface-muted/60 px-3.5 py-2.5">
            <span className="min-w-0">
              <span className="flex items-center gap-1.5 text-sm font-medium">
                <Zap className="size-3.5 text-accent" />
                <span className="truncate">{t("instantSkip")}</span>
              </span>
              <span className="block truncate text-xs text-muted">
                {t("instantSkipShort", { seconds: Math.round(settings.fast_ring_timeout_s) })}
              </span>
            </span>
            <Switch
              checked={settings.instant_skip_enabled}
              disabled={!canEdit || saving}
              onChange={(v) => patch({ instant_skip_enabled: v })}
              label={t("instantSkip")}
            />
          </label>

          <label className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface-muted/60 px-3.5 py-2.5">
            <span className="min-w-0">
              <span className="flex items-center gap-1.5 text-sm font-medium">
                <PhoneMissed className="size-3.5 text-warning" />
                <span className="truncate">{t("oneRing")}</span>
              </span>
              <span className="block truncate text-xs text-muted">
                {settings.one_ring_hangup_enabled
                  ? t("oneRingActiveShort", { seconds: settings.one_ring_duration_s })
                  : t("oneRingOffShort")}
              </span>
            </span>
            <Switch
              checked={settings.one_ring_hangup_enabled}
              disabled={!canEdit || saving}
              onChange={(v) => patch({ one_ring_hangup_enabled: v })}
              label={t("oneRing")}
            />
          </label>

          <label className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface-muted/60 px-3.5 py-2.5">
            <span className="min-w-0">
              <span className="flex items-center gap-1.5 text-sm font-medium">
                <ShieldAlert className="size-3.5 text-success" />
                <span className="truncate">{t("smartHangup")}</span>
              </span>
              <span className="block truncate text-xs text-muted">
                {t("smartHangupShort", { seconds: Math.round(settings.dead_air_timeout_s) })}
              </span>
            </span>
            <Switch
              checked={settings.hangup_on_not_interested && settings.hangup_on_offtopic_emotional}
              disabled={!canEdit || saving}
              onChange={(v) => patch({ hangup_on_not_interested: v, hangup_on_offtopic_emotional: v })}
              label={t("smartHangup")}
            />
          </label>
        </div>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            <BrainCircuit className="size-4 text-accent" /> {t("title")}
          </CardTitle>
          <Badge tone={settings.one_ring_hangup_enabled ? "warning" : "accent"}>
            {settings.one_ring_hangup_enabled ? t("modeOneRing") : t("modeStandard")}
          </Badge>
        </div>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>

      <CardContent className="flex flex-col gap-5">
        {/* Instant-Skip section */}
        <div className="flex flex-col gap-3 rounded-2xl border border-border bg-surface-muted/40 p-4">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-start gap-2.5">
              <Zap className="mt-0.5 size-4 shrink-0 text-accent" />
              <div>
                <p className="text-sm font-semibold">{t("instantSkip")}</p>
                <p className="text-xs text-muted">{t("instantSkipDesc")}</p>
              </div>
            </div>
            <Switch
              checked={settings.instant_skip_enabled}
              disabled={!canEdit || saving}
              onChange={(v) => patch({ instant_skip_enabled: v })}
              label={t("instantSkip")}
            />
          </div>

          <div className={cn("grid gap-3 sm:grid-cols-3", !settings.instant_skip_enabled && "opacity-55")}>
            <Field label={t("ringTimeoutLabel")} htmlFor="ci-ring-timeout">
              <Input
                id="ci-ring-timeout"
                type="number"
                min={6}
                max={30}
                step={1}
                disabled={!canEdit || saving || !settings.instant_skip_enabled}
                value={settings.fast_ring_timeout_s}
                onChange={(e) => {
                  const val = Math.max(6, Math.min(30, Number(e.target.value) || 12));
                  patch({ fast_ring_timeout_s: val });
                }}
              />
            </Field>
            <label className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface-solid px-3 py-2">
              <span className="text-xs font-medium">{t("skipVoicemail")}</span>
              <Switch
                checked={settings.instant_skip_voicemail}
                disabled={!canEdit || saving || !settings.instant_skip_enabled}
                onChange={(v) => patch({ instant_skip_voicemail: v })}
                label={t("skipVoicemail")}
              />
            </label>
            <label className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface-solid px-3 py-2">
              <span className="text-xs font-medium">{t("skipBusy")}</span>
              <Switch
                checked={settings.instant_skip_busy}
                disabled={!canEdit || saving || !settings.instant_skip_enabled}
                onChange={(v) => patch({ instant_skip_busy: v })}
                label={t("skipBusy")}
              />
            </label>
          </div>
        </div>

        {/* One-Ring Hangup section (OFF by default) */}
        <div className="flex flex-col gap-3 rounded-2xl border border-border bg-surface-muted/40 p-4">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-start gap-2.5">
              <PhoneMissed className="mt-0.5 size-4 shrink-0 text-warning" />
              <div>
                <p className="text-sm font-semibold">{t("oneRing")}</p>
                <p className="text-xs text-muted">{t("oneRingDesc")}</p>
              </div>
            </div>
            <Switch
              checked={settings.one_ring_hangup_enabled}
              disabled={!canEdit || saving}
              onChange={(v) => patch({ one_ring_hangup_enabled: v })}
              label={t("oneRing")}
            />
          </div>
          <div className={cn("grid gap-3 sm:grid-cols-2", !settings.one_ring_hangup_enabled && "opacity-55")}>
            <Field label={t("oneRingDuration")} htmlFor="ci-one-ring-dur">
              <Input
                id="ci-one-ring-dur"
                type="number"
                min={2.5}
                max={8}
                step={0.5}
                disabled={!canEdit || saving || !settings.one_ring_hangup_enabled}
                value={settings.one_ring_duration_s}
                onChange={(e) => {
                  const val = Math.max(2.5, Math.min(8, Number(e.target.value) || 4.5));
                  patch({ one_ring_duration_s: val });
                }}
              />
            </Field>
            <div className="flex items-center rounded-xl border border-border bg-surface-solid px-3.5 py-2 text-xs text-muted">
              {t("oneRingHint")}
            </div>
          </div>
        </div>

        {/* Smart Auto-Hangup section */}
        <div className="flex flex-col gap-3 rounded-2xl border border-border bg-surface-muted/40 p-4">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="mt-0.5 size-4 shrink-0 text-success" />
            <div>
              <p className="text-sm font-semibold">{t("smartHangup")}</p>
              <p className="text-xs text-muted">{t("smartHangupDesc")}</p>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("silenceTimeout")} htmlFor="ci-silence">
              <Input
                id="ci-silence"
                type="number"
                min={10}
                max={90}
                step={5}
                disabled={!canEdit || saving}
                value={settings.dead_air_timeout_s}
                onChange={(e) => {
                  const val = Math.max(10, Math.min(90, Number(e.target.value) || 30));
                  patch({ dead_air_timeout_s: val });
                }}
              />
            </Field>
            <Field label={t("offtopicStrikes")} htmlFor="ci-strikes">
              <Input
                id="ci-strikes"
                type="number"
                min={1}
                max={4}
                step={1}
                disabled={!canEdit || saving}
                value={settings.offtopic_strike_limit}
                onChange={(e) => {
                  const val = Math.max(1, Math.min(4, Number(e.target.value) || 2));
                  patch({ offtopic_strike_limit: val });
                }}
              />
            </Field>
          </div>

          <div className="grid gap-2.5 sm:grid-cols-3">
            <label className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface-solid px-3.5 py-2.5">
              <span className="text-xs font-medium">{t("hangupNotInterested")}</span>
              <Switch
                checked={settings.hangup_on_not_interested}
                disabled={!canEdit || saving}
                onChange={(v) => patch({ hangup_on_not_interested: v })}
                label={t("hangupNotInterested")}
              />
            </label>
            <label className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface-solid px-3.5 py-2.5">
              <span className="text-xs font-medium">{t("hangupOfftopic")}</span>
              <Switch
                checked={settings.hangup_on_offtopic_emotional}
                disabled={!canEdit || saving}
                onChange={(v) => patch({ hangup_on_offtopic_emotional: v })}
                label={t("hangupOfftopic")}
              />
            </label>
            <label className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface-solid px-3.5 py-2.5">
              <span className="flex items-center gap-1.5 text-xs font-medium">
                <PhoneForwarded className="size-3.5 text-accent" /> {t("autoLanguage")}
              </span>
              <Switch
                checked={settings.auto_language_detect}
                disabled={!canEdit || saving}
                onChange={(v) => patch({ auto_language_detect: v })}
                label={t("autoLanguage")}
              />
            </label>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
