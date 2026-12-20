"use client";
import { Activity, Building2, CircleDollarSign, Clock3, CreditCard, Inbox, PauseCircle, PhoneCall, TrendingUp, UserPlus, type LucideIcon } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { StatusDot } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatSar } from "@/lib/billing";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { SyncCard } from "@/components/sync/sync-card";
import { LoadError } from "./shared";
import type { Overview } from "./types";

export function OverviewTab() {
  const t = useTranslations("owner");
  const locale = useLocale();
  const fmt = useFormat();
  const { data, error, reload } = useApi<Overview>("/platform/overview");
  if (error) return <LoadError onRetry={reload} />;
  const val = (v: string) => (t.has(`values.${v}`) ? t(`values.${v}`) : v);
  const sar = (h: number) => `${formatSar(h, locale)} ${locale === "ar" ? "ر.س" : "SAR"}`;
  const kpis: { key: string; icon: LucideIcon; value: (d: Overview) => string; tone?: string }[] = [
    { key: "mrr", icon: TrendingUp, value: (d) => sar(d.mrr), tone: "text-success" },
    { key: "revenue", icon: CircleDollarSign, value: (d) => sar(d.revenue_30d) },
    { key: "orgs", icon: Building2, value: (d) => fmt.number(d.orgs) },
    { key: "active", icon: CreditCard, value: (d) => fmt.number(d.by_status.active ?? 0) },
    { key: "trials", icon: Clock3, value: (d) => fmt.number(d.by_status.trialing ?? 0) },
    { key: "pastDue", icon: Activity, value: (d) => fmt.number(d.by_status.past_due ?? 0), tone: "text-warning" },
    { key: "signups", icon: UserPlus, value: (d) => fmt.number(d.signups_7d) },
    { key: "minutes", icon: PhoneCall, value: (d) => fmt.number(d.minutes_this_month) },
    { key: "suspended", icon: PauseCircle, value: (d) => fmt.number(d.suspended) },
    { key: "demos", icon: Inbox, value: (d) => fmt.number(d.new_demo_requests), tone: "text-accent" },
  ];
  return (
    <div className="flex flex-col gap-6">
      <SyncCard />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        {kpis.map(({ key, icon: Icon, value, tone }) => (
          <Card key={key} className="flex flex-col gap-3 p-4 sm:p-5 animate-slide-up">
            <div className="flex items-center gap-2 text-xs font-medium text-muted">
              <Icon className="size-4" aria-hidden />
              {t(`kpi.${key}`)}
            </div>
            {data ? (
              <p className={`text-2xl font-semibold tracking-tight tabular ${tone ?? ""}`}>{value(data)}</p>
            ) : (
              <Skeleton className="h-8 w-20" />
            )}
          </Card>
        ))}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{t("health")}</CardTitle>
        </CardHeader>
        <CardContent>
          {!data ? (
            <Skeleton className="h-24" />
          ) : (
            <dl className="grid gap-x-8 gap-y-4 sm:grid-cols-2 lg:grid-cols-3">
              <HealthRow label={t("database")} ok={data.health.database} />
              <HealthRow label={t("redis")} ok={data.health.redis} />
              <HealthRow
                label={`${t("billing")} · ${val(data.health.billing_provider)}`}
                ok={data.health.billing_configured}
                okText={t("ok")}
                badText={t("notConfigured")}
              />
              <div className="flex items-center justify-between gap-3">
                <dt className="text-sm text-muted">{t("mailer")}</dt>
                <dd className="text-sm font-medium">{val(data.health.mailer)}</dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="text-sm text-muted">{t("webhooks")}</dt>
                <dd>
                  <StatusDot status={data.health.failed_webhooks_24h ? "yellow" : "green"} label={fmt.number(data.health.failed_webhooks_24h)} />
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="text-sm text-muted">{t("env")}</dt>
                <dd className="text-sm font-medium">{val(data.health.environment)}</dd>
              </div>
            </dl>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function HealthRow({ label, ok, okText, badText }: { label: string; ok: boolean; okText?: string; badText?: string }) {
  const t = useTranslations("owner");
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd>
        <StatusDot status={ok ? "green" : "red"} label={ok ? (okText ?? t("ok")) : (badText ?? t("down"))} />
      </dd>
    </div>
  );
}
