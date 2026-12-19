"use client";
import {
  CalendarClock,
  Clock3,
  Dumbbell,
  FlaskConical,
  Gauge,
  GraduationCap,
  type LucideIcon,
  RefreshCw,
  Search,
  Wallet,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useCan } from "@/components/shell/me-context";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { LoadError, useMs, useSmartSettings } from "./shared";
import type { Overview, SmartSettings } from "./types";

const SWITCHES: (keyof SmartSettings)[] = [
  "best_time_enabled",
  "hijri_dates",
  "referral_enabled",
  "enrichment_enabled",
  "shadow_enabled",
  "nightly_sparring",
  "weekly_coaching",
];

function Tile({
  icon: Icon,
  label,
  value,
  sub,
  tone,
  onClick,
}: {
  icon: LucideIcon;
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  tone?: "good" | "bad";
  onClick: () => void;
}) {
  return (
    <button onClick={onClick} className="group text-start">
      <Card className="flex h-full flex-col gap-3 p-5 transition-all group-hover:-translate-y-0.5 group-hover:shadow-lg">
        <div className="flex items-center gap-2">
          <span className="flex size-9 items-center justify-center rounded-xl bg-accent-soft text-accent">
            <Icon className="size-4" aria-hidden />
          </span>
          <span className="text-sm font-medium text-muted">{label}</span>
        </div>
        <div className={cn("text-xl font-semibold tracking-tight", tone === "good" && "text-success", tone === "bad" && "text-warning")}>
          {value}
        </div>
        {sub && <div className="text-xs text-subtle">{sub}</div>}
      </Card>
    </button>
  );
}

export function OverviewTab({ go }: { go: (tab: string) => void }) {
  const t = useTranslations("smart.overview");
  const f = useFormat();
  const ms = useMs();
  const isAdmin = useCan("admin");
  const { data, error, reload } = useApi<Overview>("/smart/overview");
  const settings = useSmartSettings();
  if (error) return <LoadError onRetry={reload} />;
  if (!data || !settings.data)
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 8 }).map((_, i) => (
          <Skeleton key={i} className="h-32 rounded-[var(--radius-card)]" />
        ))}
      </div>
    );
  const s = settings.data;
  const bt = !s.best_time_enabled
    ? t("cards.bestTimeOff")
    : data.best_time_samples < s.best_time_min_samples
      ? t("cards.bestTimeLearning", { min: f.number(s.best_time_min_samples) })
      : t("cards.bestTimeOn", { count: f.number(data.best_time_samples) });
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Tile icon={Clock3} label={t("cards.bestTime")} value={bt} onClick={() => go("bestTime")} />
        <Tile
          icon={FlaskConical}
          label={t("cards.ab")}
          value={t("cards.abValue", { running: f.number(data.ab_running), decided: f.number(data.ab_decided) })}
          onClick={() => go("abTests")}
        />
        <Tile
          icon={RefreshCw}
          label={t("cards.reactivation")}
          value={t("cards.reactivationValue", { count: data.reactivation_rules })}
          onClick={() => go("reactivation")}
        />
        <Tile
          icon={Search}
          label={t("cards.research")}
          value={t("cards.researchValue", { count: f.number(data.researched) })}
          onClick={() => go("personal")}
        />
        <Tile
          icon={Dumbbell}
          label={t("cards.practice")}
          value={data.sparring_avg !== null ? `${f.number(data.sparring_avg)} / ${f.number(100)}` : t("cards.practiceEmpty")}
          onClick={() => go("practice")}
        />
        <Tile
          icon={GraduationCap}
          label={t("cards.coaching")}
          value={t("cards.coachingValue", { count: data.coaching_pending })}
          sub={data.coaching_latest ? f.date(data.coaching_latest) : undefined}
          onClick={() => go("coaching")}
        />
        <Tile
          icon={Gauge}
          label={t("cards.latency")}
          value={data.latency.p95_ms !== null ? ms(data.latency.p95_ms) : t("cards.latencyEmpty")}
          tone={data.latency.p95_ms === null ? undefined : data.latency.meets_target ? "good" : "bad"}
          sub={t("target", { ms: ms(data.latency.target_ms) })}
          onClick={() => go("meters")}
        />
        <Tile
          icon={Wallet}
          label={t("cards.cost")}
          value={data.cost.per_meeting_sar !== null ? f.sar(data.cost.per_meeting_sar) : t("cards.costEmpty")}
          sub={data.cost.calls ? `${f.number(data.cost.calls)} · ${f.sar(data.cost.total_sar)}` : undefined}
          onClick={() => go("meters")}
        />
      </div>

      <Card className="p-5 sm:p-6">
        <div className="mb-4 flex items-center gap-2">
          <CalendarClock className="size-4 text-accent" aria-hidden />
          <h3 className="font-semibold">{t("switches")}</h3>
        </div>
        <ul className="divide-y divide-border">
          {SWITCHES.map((key) => (
            <li key={key} className="flex items-center gap-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">{t(`switch.${key}`)}</p>
                <p className="text-xs text-muted">{t(`switchHint.${key}`)}</p>
              </div>
              <Switch
                checked={!!s[key]}
                disabled={!isAdmin || settings.saving !== null}
                onChange={(v) => settings.patch({ [key]: v } as Partial<SmartSettings>)}
                label={t(`switch.${key}`)}
              />
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
