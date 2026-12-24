"use client";
import { CalendarRange, Gauge, Settings2, Timer, Wallet } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Link } from "@/i18n/navigation";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { fieldsOk } from "@/lib/validity";
import { Bar, LoadError, Section, Stat, useMs, useSmartSettings } from "./shared";
import type { Costs, Latency } from "./types";

const RANGES = [7, 30, 90] as const;

function RangePicker({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  const t = useTranslations("smart.meters");
  const f = useFormat();
  return (
    <div role="radiogroup" aria-label={t("range")} className="inline-flex gap-1 rounded-xl bg-surface-muted p-1">
      {RANGES.map((n) => (
        <button
          key={n}
          role="radio"
          aria-checked={value === n}
          onClick={() => onChange(n)}
          className={cn(
            "rounded-lg px-3 py-1.5 text-xs tabular transition-all",
            value === n ? "bg-surface-solid font-medium shadow-sm" : "text-muted hover:text-fg",
          )}
        >
          {t("days", { n: f.number(n) })}
        </button>
      ))}
    </div>
  );
}

function CostSettings() {
  const t = useTranslations("smart.meters");
  const tc = useTranslations("smart.common");
  const settings = useSmartSettings();
  const [edit, setForm] = React.useState<{ rate: string; usd: string; target: string } | null>(null);
  const form =
    edit ??
    (settings.data
      ? { rate: String(settings.data.telecom_sar_per_minute), usd: String(settings.data.usd_to_sar), target: String(settings.data.latency_target_ms) }
      : null);
  if (!form) return <Skeleton className="h-40 rounded-[var(--radius-card)]" />;
  return (
    <Section icon={Settings2} title={t("settingsTitle")} description={t("settingsText")}>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t("rate")} htmlFor="m-rate">
          <Input id="m-rate" type="number" inputMode="decimal" required min={0} max={100} step="0.01" dir="ltr" value={form.rate} onChange={(e) => setForm({ ...form, rate: e.target.value })} />
        </Field>
        <Field label={t("usdToSar")} htmlFor="m-usd">
          <Input id="m-usd" type="number" inputMode="decimal" required min={0.01} max={100} step="0.01" dir="ltr" value={form.usd} onChange={(e) => setForm({ ...form, usd: e.target.value })} />
        </Field>
        <Field label={t("target")} htmlFor="m-target">
          <Input id="m-target" type="number" inputMode="numeric" required min={300} max={10000} step={1} dir="ltr" value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} />
        </Field>
      </div>
      <div>
        <Button
          size="sm"
          loading={settings.saving !== null}
          onClick={() =>
            fieldsOk("m-rate", "m-usd", "m-target") &&
            settings.patch({ telecom_sar_per_minute: Number(form.rate), usd_to_sar: Number(form.usd), latency_target_ms: Number(form.target) })
          }
        >
          {tc("save")}
        </Button>
      </div>
    </Section>
  );
}

function CostCard({ days }: { days: number }) {
  const t = useTranslations("smart.meters");
  const f = useFormat();
  const { data, error, reload } = useApi<Costs>(`/smart/costs?days=${days}`);
  if (error) return <LoadError onRetry={reload} />;
  if (!data) return <Skeleton className="h-96 rounded-[var(--radius-card)]" />;
  const split = data.total_sar > 0 ? data.ai_sar / data.total_sar : 0;
  return (
    <Section icon={Wallet} title={t("costTitle")} description={t("costText")}>
      {data.calls === 0 ? (
        <EmptyState icon={Wallet} title={t("noCost")} className="py-8" />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label={t("total")} value={f.sar(data.total_sar)} hint={t("callsCount", { count: data.calls })} />
            <Stat label={t("perCall")} value={f.sar(data.per_call_sar)} />
            <Stat label={t("perMeeting")} value={f.sar(data.per_meeting_sar)} tone="accent" hint={t("meetingsCount", { count: data.meetings })} />
            <Stat label={t("minutes")} value={f.number(Math.round(data.minutes))} />
          </div>
          <div className="flex flex-col gap-2">
            <div className="flex h-3 overflow-hidden rounded-full bg-surface-muted" role="img" aria-label={`${t("ai")} ${f.sar(data.ai_sar)} · ${t("phone")} ${f.sar(data.phone_sar)}`}>
              <div className="h-full bg-accent transition-all duration-700" style={{ width: `${split * 100}%` }} />
              <div className="h-full flex-1 bg-warning/70" />
            </div>
            <div className="flex flex-wrap justify-between gap-2 text-xs text-muted">
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-full bg-accent" aria-hidden /> {t("ai")} · <span className="tabular">{f.sar(data.ai_sar)}</span>
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-full bg-warning/70" aria-hidden /> {t("phone")} · <span className="tabular">{f.sar(data.phone_sar)}</span>
              </span>
            </div>
          </div>
          <div className="flex flex-col gap-2">
            <h4 className="text-sm font-semibold">{t("byCampaign")}</h4>
            {/* Table on wide screens, stacked rows on phones. */}
            <div className="hidden overflow-hidden rounded-2xl border border-border md:block">
              <table className="w-full text-sm">
                <thead className="bg-surface-muted text-xs text-muted">
                  <tr>
                    <th className="px-3 py-2 text-start font-medium">{t("campaign")}</th>
                    <th className="px-3 py-2 text-end font-medium">{t("calls")}</th>
                    <th className="px-3 py-2 text-end font-medium">{t("meetings")}</th>
                    <th className="px-3 py-2 text-end font-medium">{t("total")}</th>
                    <th className="px-3 py-2 text-end font-medium">{t("perMeeting")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.campaigns.map((c) => (
                    <tr key={c.campaign_id ?? "none"}>
                      <td className="max-w-56 truncate px-3 py-2">{c.campaign_id ? c.name : <span className="text-subtle">{t("noCampaign")}</span>}</td>
                      <td className="px-3 py-2 text-end tabular">{f.number(c.calls)}</td>
                      <td className="px-3 py-2 text-end tabular">{f.number(c.meetings)}</td>
                      <td className="px-3 py-2 text-end tabular">{f.sar(c.total_sar)}</td>
                      <td className="px-3 py-2 text-end tabular font-medium">{f.sar(c.per_meeting_sar)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <ul className="flex flex-col gap-2 md:hidden">
              {data.campaigns.map((c) => (
                <li key={c.campaign_id ?? "none"} className="rounded-2xl bg-surface-muted p-3">
                  <p className="truncate text-sm font-medium">{c.campaign_id ? c.name : t("noCampaign")}</p>
                  <p className="mt-1 flex flex-wrap gap-x-3 text-xs text-muted tabular">
                    <span>
                      {t("calls")}: {f.number(c.calls)}
                    </span>
                    <span>
                      {t("total")}: {f.sar(c.total_sar)}
                    </span>
                    <span>
                      {t("perMeeting")}: {f.sar(c.per_meeting_sar)}
                    </span>
                  </p>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
      <p className="text-xs text-subtle">{t("allAi", { v: f.sar(data.all_ai_sar) })}</p>
    </Section>
  );
}

function LatencyChart({ data }: { data: Latency }) {
  const t = useTranslations("smart.meters");
  const f = useFormat();
  const ms = useMs();
  const days = data.by_day.filter((d) => d.turns > 0);
  if (days.length === 0) return null;
  const max = Math.max(data.target_ms * 1.25, ...days.map((d) => d.p95_ms ?? 0));
  const targetPct = (data.target_ms / max) * 100;
  return (
    <div className="flex flex-col gap-2">
      <h4 className="text-sm font-semibold">{t("byDay")}</h4>
      <div className="rounded-2xl bg-surface-muted px-3 pb-2 pt-3" role="img" aria-label={t("byDay")}>
        <div className="relative flex h-32 items-end gap-1.5">
          <div className="pointer-events-none absolute inset-x-0 border-t border-dashed border-danger/60" style={{ bottom: `${targetPct}%` }} aria-hidden />
          {days.map((d) => {
            const p95 = ((d.p95_ms ?? 0) / max) * 100;
            const p50 = ((d.p50_ms ?? 0) / max) * 100;
            const over = (d.p95_ms ?? 0) > data.target_ms;
            return (
              <div key={d.day} className="relative flex h-full min-w-0 flex-1 justify-center" title={`${f.date(d.day)} · p50 ${ms(d.p50_ms)} · p95 ${ms(d.p95_ms)}`}>
                <div className="relative h-full w-full max-w-8">
                  <div className={cn("absolute inset-x-0 bottom-0 rounded-t-md opacity-35", over ? "bg-warning" : "bg-accent")} style={{ height: `${p95}%` }} />
                  <div className={cn("absolute inset-x-0 bottom-0 rounded-t-md transition-all duration-700", over ? "bg-warning" : "bg-accent")} style={{ height: `${p50}%` }} />
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-1.5 flex gap-1.5">
          {days.map((d) => (
            <span key={d.day} className="min-w-0 flex-1 text-center text-[10px] text-subtle tabular">
              {f.number(Number(d.day.slice(8, 10)))}
            </span>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap gap-3 text-[11px] text-muted">
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-accent" aria-hidden /> {t("p50")}
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-accent opacity-35" aria-hidden /> {t("p95")}
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-3 border-t border-dashed border-danger" aria-hidden /> {t("targetLine", { ms: ms(data.target_ms) })}
        </span>
      </div>
    </div>
  );
}

function LatencyCard({ days }: { days: number }) {
  const t = useTranslations("smart.meters");
  const f = useFormat();
  const ms = useMs();
  const { data, error, reload } = useApi<Latency>(`/smart/latency?days=${Math.min(days, 90)}`);
  if (error) return <LoadError onRetry={reload} />;
  if (!data) return <Skeleton className="h-96 rounded-[var(--radius-card)]" />;
  const modes = Object.entries(data.by_mode);
  return (
    <Section
      icon={Gauge}
      title={t("latencyTitle")}
      description={t("latencyText", { target: ms(data.target_ms) })}
      aside={data.turns > 0 ? <Badge tone={data.meets_target ? "success" : "warning"}>{data.meets_target ? t("meets") : t("misses")}</Badge> : undefined}
    >
      {data.turns === 0 ? (
        <EmptyState icon={Timer} title={t("noLatency")} className="py-8" />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
            <Stat label={t("p50")} value={ms(data.p50_ms)} tone={(data.p50_ms ?? 0) <= data.target_ms ? "good" : "bad"} />
            <Stat label={t("p95")} value={ms(data.p95_ms)} tone={data.meets_target ? "good" : "bad"} />
            <Stat
              className="col-span-2 lg:col-span-1"
              label={t("underTarget")}
              value={data.under_target === null ? "—" : f.percent(data.under_target)}
              hint={t("turns", { count: data.turns })}
            />
          </div>
          <LatencyChart data={data} />
          {modes.length > 0 && (
            <div className="flex flex-col gap-3">
              <h4 className="text-sm font-semibold">{t("byMode")}</h4>
              {modes.map(([mode, m]) => (
                <div key={mode} className="flex flex-col gap-1.5">
                  <div className="flex items-center justify-between gap-3 text-sm">
                    <span>{t.has(`modes.${mode}`) ? t(`modes.${mode}` as "modes.unknown") : mode}</span>
                    <span className="text-xs text-muted tabular">
                      p50 {ms(m.p50_ms)} · p95 {ms(m.p95_ms)}
                    </span>
                  </div>
                  <Bar value={Math.min(1, (m.p95_ms ?? 0) / (data.target_ms * 2))} tone={(m.p95_ms ?? 0) <= data.target_ms ? "success" : "warning"} />
                </div>
              ))}
            </div>
          )}
          {data.slowest.length > 0 && (
            <div className="flex flex-col gap-2">
              <h4 className="text-sm font-semibold">{t("slowest")}</h4>
              <ul className="flex flex-col divide-y divide-border overflow-hidden rounded-2xl border border-border">
                {data.slowest.slice(0, 5).map((s) => (
                  <li key={s.call_id}>
                    <Link href={`/calls/${s.call_id}`} className="flex items-center gap-3 px-3 py-2.5 text-sm hover:bg-surface-muted">
                      <span className="min-w-0 flex-1">
                        <span className="block truncate">{f.dateTime(s.at)}</span>
                        <span className="text-[11px] text-subtle">
                          {(t.has(`modes.${s.mode}`) ? t(`modes.${s.mode}` as "modes.unknown") : s.mode) + (s.provider ? ` · ${s.provider}` : "")}
                        </span>
                      </span>
                      <span className={cn("tabular font-medium", (s.p95_ms ?? 0) > data.target_ms ? "text-warning" : "text-success")}>{ms(s.p95_ms)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </Section>
  );
}

export function MetersTab() {
  const t = useTranslations("smart.meters");
  const isAdmin = useCan("admin");
  const [days, setDays] = React.useState(30);
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="flex items-center gap-2 text-sm text-muted">
          <CalendarRange className="size-4" aria-hidden /> {t("rangeHint")}
        </p>
        <RangePicker value={days} onChange={setDays} />
      </div>
      <div className="grid gap-5 xl:grid-cols-2">
        <CostCard days={days} />
        <LatencyCard days={days} />
      </div>
      {isAdmin && <CostSettings />}
    </div>
  );
}
