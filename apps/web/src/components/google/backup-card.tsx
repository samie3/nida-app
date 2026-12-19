"use client";
import { AlertTriangle, CheckCircle2, CloudUpload, HardDrive, Loader2, Lock, Settings2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Select } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { fileSize, type BackupRun, type GoogleStatus } from "./types";

const RETENTION = [7, 14, 30, 60, 90, 180, 365];

/** "02:00" style hour label in the locale's digits (Riyadh time). */
function useHourLabel() {
  const locale = useLocale();
  return React.useMemo(() => {
    const fmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-SA" : "en-GB", { hour: "numeric", minute: "2-digit", timeZone: "UTC", calendar: "gregory" });
    return (h: number) => fmt.format(new Date(Date.UTC(2026, 0, 1, h, 0)));
  }, [locale]);
}

function BackupSettings({ status, onSaved }: { status: GoogleStatus; onSaved: () => void }) {
  const t = useTranslations("google.drive");
  const toast = useToast();
  const errorText = useErrorText();
  const hour = useHourLabel();
  const [form, setForm] = React.useState(status.drive);
  const [busy, setBusy] = React.useState(false);
  const set = <K extends keyof GoogleStatus["drive"]>(k: K, v: GoogleStatus["drive"][K]) => setForm((p) => ({ ...p, [k]: v }));

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const { enabled, hour: h, retention_days, include_recordings } = form;
      await api("/google/settings", { method: "PATCH", body: { drive: { enabled, hour: h, retention_days, include_recordings } } });
      toast(t("saved"));
      onSaved();
    } catch (e2) {
      toast(errorText(e2), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-4 rounded-2xl bg-surface-muted p-4 animate-fade-in">
      <div className="flex items-center justify-between gap-3">
        <span className="text-sm font-medium">{t("enabled")}</span>
        <Switch checked={form.enabled} onChange={(v) => set("enabled", v)} label={t("enabled")} />
      </div>
      <div className={cn("grid gap-4 sm:grid-cols-2", !form.enabled && "opacity-60")}>
        <Field label={t("hour")} hint={t("hourHint")} htmlFor="bk-hour">
          <Select id="bk-hour" value={form.hour} disabled={!form.enabled} onChange={(e) => set("hour", Number(e.target.value))}>
            {Array.from({ length: 24 }, (_, h) => (
              <option key={h} value={h}>
                {hour(h)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t("retention")} htmlFor="bk-keep">
          <Select id="bk-keep" value={form.retention_days} onChange={(e) => set("retention_days", Number(e.target.value))}>
            {(RETENTION.includes(form.retention_days) ? RETENTION : [...RETENTION, form.retention_days].sort((a, b) => a - b)).map((d) => (
              <option key={d} value={d}>
                {t("days", { n: d })}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="flex items-center justify-between gap-3">
        <span className="text-sm font-medium">{t("recordings")}</span>
        <Switch checked={form.include_recordings} onChange={(v) => set("include_recordings", v)} label={t("recordings")} />
      </div>
      <Button type="submit" loading={busy} className="self-start">
        {t("save")}
      </Button>
    </form>
  );
}

function RunRow({ run }: { run: BackupRun }) {
  const t = useTranslations("google.drive");
  const f = useFormat();
  const errorText = useErrorText();
  const when = run.finished_at ?? run.started_at;
  return (
    <li className="flex items-start gap-3 py-2.5">
      <span
        className={cn(
          "mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full",
          run.status === "ok" ? "bg-success-soft text-success" : run.status === "error" ? "bg-danger-soft text-danger" : "bg-accent-soft text-accent",
        )}
      >
        {run.status === "ok" ? <CheckCircle2 className="size-4" /> : run.status === "error" ? <AlertTriangle className="size-4" /> : <Loader2 className="size-4 animate-spin" />}
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-medium">{when ? f.dateTime(when) : "—"}</span>
          <Badge className="px-2 py-0">{t(`trigger.${run.trigger}`)}</Badge>
        </p>
        {run.status === "ok" && (
          <p className="text-xs text-subtle">
            {t("row", { rows: f.number(run.rows), size: fileSize(run.size_bytes, f.number), recs: f.number(run.recordings_uploaded) })}
          </p>
        )}
        {run.status === "running" && <p className="text-xs text-subtle">{t("running")}</p>}
        {run.status === "error" && <p className="text-xs text-danger">{errorText(new ApiError(0, run.error ?? "error"))}</p>}
      </div>
    </li>
  );
}

export function BackupCard({ status, onSaved }: { status: GoogleStatus; onSaved: () => void }) {
  const t = useTranslations("google.drive");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const canAdmin = useCan("admin");
  const hour = useHourLabel();
  const runs = useApi<BackupRun[]>(canAdmin ? "/google/backup/runs" : null);
  const [settings, setSettings] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const d = status.drive;

  async function runNow() {
    setBusy(true);
    try {
      const r = await api<BackupRun>("/google/backup/run", { method: "POST" });
      if (r.status === "ok") toast(t("done"));
      else toast(`${t("failed")}: ${errorText(new ApiError(0, r.error ?? "error"))}`, "error");
      runs.reload();
      onSaved();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  const list = runs.data ?? [];
  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <CardTitle className="flex items-center gap-2">
              <HardDrive className="size-4 text-accent" /> {t("title")}
            </CardTitle>
            <CardDescription>{t("body")}</CardDescription>
          </div>
          {canAdmin && (
            <Button variant="ghost" size="icon" aria-label={t("save")} aria-expanded={settings} onClick={() => setSettings((s) => !s)}>
              <Settings2 />
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={d.enabled ? "success" : "neutral"}>
            {d.enabled ? t("nightlyAt", { time: hour(d.hour) }) : t("off")}
          </Badge>
          <Badge>{t("keeps", { n: d.retention_days })}</Badge>
          <Badge>
            <Lock className="size-3" /> {t("noSecrets")}
          </Badge>
        </div>
        {settings && <BackupSettings status={status} onSaved={onSaved} />}
        {d.last_backup_error && (
          <p className="flex items-start gap-2 rounded-2xl bg-danger-soft p-3 text-sm text-danger" role="alert">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {t("failed")}: {errorText(new ApiError(0, d.last_backup_error))}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          {canAdmin && (
            <Button size="sm" onClick={runNow} loading={busy}>
              <CloudUpload /> {busy ? t("running") : t("run")}
            </Button>
          )}
          <span className="text-xs text-subtle">{d.last_backup_at ? t("lastBackup", { when: f.ago(d.last_backup_at) }) : t("none")}</span>
        </div>
        {canAdmin && (
          <div>
            <p className="mb-1 text-sm font-medium">{t("history")}</p>
            {runs.loading && !runs.data ? (
              <SkeletonRows rows={2} />
            ) : list.length === 0 ? (
              <EmptyState icon={HardDrive} title={t("none")} description={t("noneBody")} className="py-6" />
            ) : (
              <ul className="divide-y divide-[var(--border)]">
                {list.slice(0, 5).map((r) => (
                  <RunRow key={r.id} run={r} />
                ))}
              </ul>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
