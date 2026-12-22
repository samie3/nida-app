"use client";
import { AlertTriangle, Clock, Headphones, Mic, Moon } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { CallingBanner, useClock, useNow } from "@/components/calls/shared";
import type { City, Rules, Today } from "@/components/calls/types";
import { CallIntelligencePanel } from "@/components/calls/call-intelligence-panel";
import { useCan } from "@/components/shell/me-context";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const ORDER = ["fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha"];

export function CallRulesTab() {
  const t = useTranslations("callRules");
  const tp = useTranslations("calling.prayers");
  const td = useTranslations("days");
  const tc = useTranslations("common");
  const locale = useLocale();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const clock = useClock();
  const rules = useApi<Rules>("/compliance/rules");
  const today = useApi<Today>("/compliance/today");
  const f = useFormat();
  const cities = useApi<City[]>("/compliance/cities");
  // Edits live in `edits` on top of the saved rules (no copying server data into state in an effect).
  const [edits, setEdits] = React.useState<Partial<Rules>>({});
  const [busy, setBusy] = React.useState(false);
  const now = useNow(30000);
  const draft: Rules | null = rules.data ? { ...rules.data, ...edits } : null;
  const set = <K extends keyof Rules>(k: K, v: Rules[K]) => setEdits((e) => ({ ...e, [k]: v }));

  if (!draft)
    return (
      <Card className="p-6">
        <SkeletonRows rows={4} />
      </Card>
    );

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!draft) return;
    setBusy(true);
    try {
      const body = {
        allowed_start: draft.allowed_start,
        allowed_end: draft.allowed_end,
        allowed_days: draft.allowed_days,
        prayer_city: draft.prayer_city,
        pause_before_min: Number(draft.pause_before_min),
        pause_after_min: Number(draft.pause_after_min),
        jumuah_before_min: Number(draft.jumuah_before_min),
        jumuah_after_min: Number(draft.jumuah_after_min),
        ramadan_mode: draft.ramadan_mode,
        recording_enabled: draft.recording_enabled,
        recording_retention_days: Number(draft.recording_retention_days),
        recording_stereo: !!draft.recording_stereo,
      };
      const saved = await api<Rules>("/compliance/rules", { method: "PATCH", body });
      rules.setData(saved);
      setEdits({});
      today.reload();
      toast(tc("saved"));
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  }

  const warnings = rules.data?.warnings ?? [];
  return (
    <div className="flex flex-col gap-5">
      <CallIntelligencePanel mode="full" canEdit={canAdmin} />
      <form onSubmit={save} className="grid gap-5 lg:grid-cols-5">
      <div className="flex flex-col gap-5 lg:col-span-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Clock className="size-4 text-accent" /> {t("title")}
            </CardTitle>
            <CardDescription>{t("subtitle")}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {warnings.length > 0 && (
              <ul className="flex flex-col gap-1.5">
                {warnings.map((w) => (
                  <li key={w} className="flex items-start gap-2 rounded-xl bg-warning-soft px-3 py-2 text-sm text-warning">
                    <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {t.has(`warnings.${w}`) ? t(`warnings.${w}`) : w}
                  </li>
                ))}
              </ul>
            )}
            <div className="grid grid-cols-2 gap-3">
              <Field label={t("from")} htmlFor="cr-from">
                <Input id="cr-from" type="time" dir="ltr" disabled={!canAdmin} value={draft.allowed_start} onChange={(e) => set("allowed_start", e.target.value)} />
              </Field>
              <Field label={t("to")} htmlFor="cr-to">
                <Input id="cr-to" type="time" dir="ltr" disabled={!canAdmin} value={draft.allowed_end} onChange={(e) => set("allowed_end", e.target.value)} />
              </Field>
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium">{t("days")}</span>
              <div className="flex flex-wrap gap-2">
                {[6, 0, 1, 2, 3, 4, 5].map((d) => {
                  const on = draft.allowed_days.includes(d);
                  return (
                    <button
                      key={d}
                      type="button"
                      disabled={!canAdmin}
                      aria-pressed={on}
                      onClick={() => set("allowed_days", on ? draft.allowed_days.filter((x) => x !== d) : [...draft.allowed_days, d].sort())}
                      className={cn("min-w-16 rounded-xl border px-3 py-2 text-sm transition disabled:opacity-60", on ? "border-accent bg-accent text-accent-fg" : "border-border hover:bg-surface-muted")}
                    >
                      {td(String(d))}
                    </button>
                  );
                })}
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Moon className="size-4 text-accent" /> {t("prayerTitle")}
            </CardTitle>
            <CardDescription>{t("prayerBody")}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <Field label={t("city")} htmlFor="cr-city">
              <Select id="cr-city" disabled={!canAdmin} value={draft.prayer_city} onChange={(e) => set("prayer_city", e.target.value)}>
                {(cities.data ?? []).map((c) => (
                  <option key={c.key} value={c.key}>
                    {locale === "ar" ? c.ar : c.en}
                  </option>
                ))}
                {draft.prayer_city === "custom" && <option value="custom">{t("customCity")}</option>}
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Field label={t("before")} htmlFor="cr-b">
                <Input id="cr-b" type="number" min={0} max={60} disabled={!canAdmin} value={draft.pause_before_min} onChange={(e) => set("pause_before_min", Number(e.target.value))} />
              </Field>
              <Field label={t("after")} htmlFor="cr-a">
                <Input id="cr-a" type="number" min={0} max={90} disabled={!canAdmin} value={draft.pause_after_min} onChange={(e) => set("pause_after_min", Number(e.target.value))} />
              </Field>
              <Field label={t("jumuahBefore")} htmlFor="cr-jb">
                <Input id="cr-jb" type="number" min={0} max={120} disabled={!canAdmin} value={draft.jumuah_before_min} onChange={(e) => set("jumuah_before_min", Number(e.target.value))} />
              </Field>
              <Field label={t("jumuahAfter")} htmlFor="cr-ja">
                <Input id="cr-ja" type="number" min={0} max={180} disabled={!canAdmin} value={draft.jumuah_after_min} onChange={(e) => set("jumuah_after_min", Number(e.target.value))} />
              </Field>
            </div>
            <label className="flex items-center justify-between gap-4 rounded-xl bg-surface-muted px-4 py-3">
              <span className="flex flex-col">
                <span className="text-sm font-medium">{t("ramadan")}</span>
                <span className="text-xs text-muted">{t("ramadanHint")}</span>
              </span>
              <Switch checked={draft.ramadan_mode} disabled={!canAdmin} onChange={(v) => set("ramadan_mode", v)} label={t("ramadan")} />
            </label>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Mic className="size-4 text-accent" /> {t("recordingTitle")}
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <label className="flex items-center justify-between gap-4 rounded-xl bg-surface-muted px-4 py-3">
              <span className="flex flex-col">
                <span className="text-sm font-medium">{t("recording")}</span>
                <span className="text-xs text-muted">{t("recordingHint")}</span>
              </span>
              <Switch checked={draft.recording_enabled} disabled={!canAdmin} onChange={(v) => set("recording_enabled", v)} label={t("recording")} />
            </label>
            <label className={cn("flex items-center justify-between gap-4 rounded-xl bg-surface-muted px-4 py-3", !draft.recording_enabled && "opacity-60")}>
              <span className="flex items-start gap-2">
                <Headphones className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
                <span className="flex flex-col">
                  <span className="text-sm font-medium">{t("stereo")}</span>
                  <span className="text-xs text-muted">{t("stereoHint")}</span>
                </span>
              </span>
              <Switch checked={!!draft.recording_stereo} disabled={!canAdmin || !draft.recording_enabled} onChange={(v) => set("recording_stereo", v)} label={t("stereo")} />
            </label>
            <Field label={t("retention")} htmlFor="cr-ret">
              <Input id="cr-ret" type="number" min={1} max={3650} disabled={!canAdmin || !draft.recording_enabled} value={draft.recording_retention_days} onChange={(e) => set("recording_retention_days", Number(e.target.value))} className="max-w-40" />
            </Field>
          </CardContent>
        </Card>

        {canAdmin && (
          <Button type="submit" size="lg" loading={busy} className="self-start">
            {tc("save")}
          </Button>
        )}
      </div>

      <div className="flex flex-col gap-5 lg:col-span-2">
        <Card className="lg:sticky lg:top-6">
          <CardHeader>
            <CardTitle>{t("todayTitle")}</CardTitle>
            {today.data && <CardDescription>{f.date(`${today.data.date}T12:00:00Z`)}</CardDescription>}
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {!today.data ? (
              <SkeletonRows rows={3} />
            ) : (
              <>
                <CallingBanner status={today.data} />
                {!today.data.prayer_pause && <p className="text-xs text-warning">{t("prayerOff")}</p>}
                <ul className="flex flex-col divide-y divide-[var(--border)]">
                  {ORDER.filter((k) => today.data!.prayers[k]).map((k) => {
                    const at = today.data!.prayers[k];
                    const pause = today.data!.pauses.find((p) => p.name === k || (k === "dhuhr" && p.name === "jumuah"));
                    const name = pause?.name === "jumuah" ? "jumuah" : k;
                    const active = pause && new Date(pause.start).getTime() <= now && now < new Date(pause.end).getTime();
                    return (
                      <li key={k} className={cn("flex items-center justify-between py-2.5", active && "font-semibold text-warning")}>
                        <span className="text-sm">{tp(name)}</span>
                        <span className="flex flex-col items-end">
                          <span className="text-sm tabular">{clock(at)}</span>
                          {pause && <span className="text-[11px] text-subtle">{t("pause", { start: clock(pause.start), end: clock(pause.end) })}</span>}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </form>
    </div>
  );
}
