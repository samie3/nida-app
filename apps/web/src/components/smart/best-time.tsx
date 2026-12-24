"use client";
import { Clock3, Settings2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { fieldsOk } from "@/lib/validity";
import { LoadError, Section, Stat, useSmartSettings } from "./shared";
import type { BestTime } from "./types";

// Saudi week order: Sunday first. Values are Python weekdays (0 = Monday).
const DAY_ORDER = [6, 0, 1, 2, 3, 4, 5];
const HOURS = Array.from({ length: 16 }, (_, i) => i + 8); // 08:00 – 23:00

export function useDayNames() {
  const locale = useLocale();
  return React.useMemo(() => {
    const fmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-SA" : "en-GB", { weekday: "short", timeZone: "UTC" });
    // 2024-01-01 was a Monday.
    return Array.from({ length: 7 }, (_, i) => fmt.format(new Date(Date.UTC(2024, 0, 1 + i))));
  }, [locale]);
}

export function useHour() {
  const locale = useLocale();
  return React.useMemo(() => {
    const fmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-SA" : "en-GB", { hour: "numeric", timeZone: "UTC", hour12: locale === "ar" });
    return (h: number) => fmt.format(new Date(Date.UTC(2024, 0, 1, h)));
  }, [locale]);
}

function cellStyle(rate: number | null): React.CSSProperties {
  if (rate === null) return {};
  // accent with opacity by answer rate (min 10 % so a cell with data is always visible)
  return { backgroundColor: `color-mix(in oklab, var(--accent) ${Math.round(10 + rate * 85)}%, transparent)` };
}

export function BestTimeTab() {
  const t = useTranslations("smart.bestTime");
  const f = useFormat();
  const days = useDayNames();
  const hour = useHour();
  const tc = useTranslations("smart.common");
  const isAdmin = useCan("admin");
  const { data, error, reload } = useApi<BestTime>("/smart/best-time");
  const settings = useSmartSettings();
  const [edit, setForm] = React.useState<{ min: number; defer: number } | null>(null);
  const form = edit ?? (settings.data ? { min: settings.data.best_time_min_samples, defer: settings.data.best_time_max_defer_hours } : null);

  if (error) return <LoadError onRetry={reload} />;
  if (!data) return <Skeleton className="h-96 rounded-[var(--radius-card)]" />;

  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_320px]">
      <Card className="p-5 sm:p-6">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="font-semibold tracking-tight">{t("title")}</h3>
            <p className="mt-1 max-w-2xl text-sm text-muted">{t("description")}</p>
          </div>
          <Badge tone={data.learning ? "warning" : "success"}>{t("samples", { count: f.number(data.samples) })}</Badge>
        </div>
        {data.samples === 0 ? (
          <EmptyState icon={Clock3} title={t("emptyTitle")} description={t("emptyText")} />
        ) : (
          <>
            {data.learning && (
              <p className="mb-4 rounded-xl bg-warning-soft px-3 py-2 text-sm text-warning">
                {t("learning", { have: f.number(data.samples), min: f.number(data.min_samples) })}
              </p>
            )}
            <div className="-mx-1 overflow-x-auto px-1 pb-2">
              <table className="w-full min-w-[640px] border-separate" style={{ borderSpacing: 3 }}>
                <thead>
                  <tr>
                    <th className="w-12" />
                    {HOURS.map((h) => (
                      <th key={h} className="text-[10px] font-normal text-subtle">
                        {hour(h)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {DAY_ORDER.map((d) => (
                    <tr key={d}>
                      <th className="pe-2 text-start text-xs font-medium text-muted">{days[d]}</th>
                      {HOURS.map((h) => {
                        const c = data.grid[d][h];
                        const label = c.calls
                          ? t("cell", { day: days[d], hour: hour(h), rate: f.percent(c.rate ?? 0), calls: f.number(c.calls) })
                          : `${days[d]} ${hour(h)}: ${t("noData")}`;
                        return (
                          <td key={h} title={label} aria-label={label} className="h-8 rounded-md bg-surface-muted p-0" style={cellStyle(c.rate)} />
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-3 flex items-center justify-end gap-2 text-xs text-subtle">
              <span>{t("legendLow")}</span>
              <span
                className="h-2 w-24 rounded-full rtl:-scale-x-100"
                style={{ background: "linear-gradient(to right, color-mix(in oklab, var(--accent) 10%, transparent), var(--accent))" }}
              />
              <span>{t("legendHigh")}</span>
            </div>
          </>
        )}
      </Card>

      <div className="flex flex-col gap-4">
        <Stat label={t("overall", { rate: "" }).trim()} value={data.overall_rate !== null ? f.percent(data.overall_rate) : "—"} />
        <Stat
          label={t("bestHours")}
          value={data.best_hours.length ? data.best_hours.map(hour).join(" · ") : "—"}
          tone="accent"
        />
        {form && settings.data && (
          <Section icon={Settings2} title={t("settings")}>
            <Field label={t("minSamples")} htmlFor="bt-min">
              <Input id="bt-min" type="number" required min={0} max={10000} step={1} value={Number.isNaN(form.min) ? "" : form.min} disabled={!isAdmin}
                onChange={(e) => setForm({ ...form, min: e.target.value === "" ? Number.NaN : Number(e.target.value) })} />
            </Field>
            <Field label={t("maxDefer")} htmlFor="bt-defer">
              <Input id="bt-defer" type="number" required min={1} max={168} step={1} value={Number.isNaN(form.defer) ? "" : form.defer} disabled={!isAdmin}
                onChange={(e) => setForm({ ...form, defer: e.target.value === "" ? Number.NaN : Number(e.target.value) })} />
            </Field>
            {isAdmin && (
              <Button
                loading={settings.saving !== null}
                onClick={async () => {
                  if (!fieldsOk("bt-min", "bt-defer")) return;
                  if (await settings.patch({ best_time_min_samples: form.min, best_time_max_defer_hours: form.defer })) reload();
                }}
              >
                {tc("save")}
              </Button>
            )}
          </Section>
        )}
      </div>
    </div>
  );
}
