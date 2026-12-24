"use client";
import { stageLabel } from "@/components/leads/types";
import { ArrowLeft, ArrowRight, CalendarCheck, CheckCircle2, Circle, PhoneCall, ShieldCheck, Sparkles, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { CallingBanner, usePoll } from "@/components/calls/shared";
import { StopAllButton } from "@/components/calls/stop-all";
import type { LiveBoard } from "@/components/calls/types";
import { StatusDot, type Health } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useMe } from "@/components/shell/me-context";
import { Link } from "@/i18n/navigation";
import { useFormat } from "@/lib/format";
import { safeTimeZone } from "@/lib/timezone";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Summary = {
  contacts: number;
  new_this_week: number;
  with_consent: number;
  dnc: number;
  stages: { id: string; key?: string; name: string; count: number }[];
  checklist: Record<string, boolean>;
  calls_today: number | null;
  meetings_booked: number | null;
  meetings_today?: number;
};
type ProviderHealth = { provider: string; name: string; health: Health; keys: number }[];

const CHECK_LINKS: Record<string, string> = {
  profile: "/workspace",
  products: "/workspace?tab=products&open=add",
  knowledge: "/workspace?tab=knowledge",
  team: "/workspace?tab=team&open=add",
  leads: "/import",
  keys: "/integrations",
  line: "/phones",
  agent: "/agent-studio",
};
type Readiness = { steps?: { id: string; ready: boolean; href?: string }[] };
const WORST: Health[] = ["red", "yellow", "green", "unknown"];

/** One KPI tile. With `href` the whole tile opens the list behind the number. */
function Stat({ label, value, icon: Icon, hint, href }: { label: string; value: string; icon: typeof Users; hint?: string; href?: string }) {
  const body = (
    <Card className={cn("flex h-full flex-col p-4 sm:p-5", href && "transition hover:border-border-strong hover:shadow-pop")}>
      <div className="flex items-center gap-2">
        <Icon className="size-4 shrink-0 text-subtle" aria-hidden />
        <p className="truncate text-[13px] font-medium text-muted">{label}</p>
      </div>
      <p className="mt-3 text-[28px] font-semibold leading-none tracking-tight tabular">{value}</p>
      {hint && <p className="mt-2 truncate text-xs text-subtle">{hint}</p>}
    </Card>
  );
  return href ? (
    <Link href={href} className="block rounded-[var(--radius-card)] animate-fade-in">
      {body}
    </Link>
  ) : (
    <div className="animate-fade-in">{body}</div>
  );
}

export default function HomePage() {
  const t = useTranslations("home");
  const ti = useTranslations("integrations");
  const me = useMe();
  const f = useFormat();
  const locale = useLocale();
  const { data, loading } = useApi<Summary>("/dashboard/summary");
  const health = useApi<ProviderHealth>("/integrations/health");
  const live = useApi<LiveBoard>("/calls/live");
  const ready = useApi<Readiness>("/call-intelligence/onboarding/status");
  usePoll(live.reload, 15000);
  const Arrow = locale === "ar" ? ArrowLeft : ArrowRight;

  const hour = Number(new Intl.DateTimeFormat("en", { hour: "numeric", hourCycle: "h23", timeZone: safeTimeZone(me.org.timezone) }).format(new Date()));
  const greet = hour < 12 ? t("morning") : hour < 18 ? t("afternoon") : t("evening");
  const firstName = (me.user.full_name || "").split(" ")[0];

  // One setup list on Home: the business checklist plus "phone line" and "agent" from the call readiness check.
  const steps = ready.data?.steps ?? [];
  const extra: [string, boolean][] = ready.data ? [["line", steps[0]?.ready === true], ["agent", steps[1]?.ready === true]] : [];
  const checklist: [string, boolean][] = data ? [...extra, ...Object.entries(data.checklist)] : [];
  const done = checklist.filter(([, v]) => v).length;
  const maxStage = Math.max(1, ...(data?.stages.map((s) => s.count) ?? [1]));

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between animate-fade-in">
        <div className="min-w-0">
          <p className="truncate text-[13px] font-medium text-subtle">{me.org.name}</p>
          <h1 className="mt-1 text-2xl font-semibold leading-tight tracking-tight sm:text-[28px]">
            {greet}
            {firstName && `${locale === "ar" ? "، " : ", "}${firstName}`}
          </h1>
        </div>
        <StopAllButton status={live.data?.status} onChange={live.reload} className="self-start sm:self-auto" />
      </div>

      {live.data && (live.data.status.paused || live.data.running_campaigns > 0 || live.data.calls.length > 0) && (
        <Link href="/calls" className="animate-fade-in">
          <CallingBanner status={live.data.status} />
        </Link>
      )}

      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        {loading || !data ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[108px] rounded-[var(--radius-card)] sm:h-[116px]" />)
        ) : (
          <>
            <Stat label={t("leads")} value={f.number(data.contacts)} icon={Users} hint={t("newThisWeek", { n: f.number(data.new_this_week) })} href="/leads" />
            <Stat
              label={t("consented")}
              value={f.number(data.with_consent)}
              icon={ShieldCheck}
              hint={t("dnc", { n: f.number(data.dnc) })}
              href="/leads?consent=true"
            />
            <Stat
              href={live.data && live.data.callbacks_due > 0 ? "/calls?tab=callbacks" : "/calls"}
              label={t("callsToday")}
              value={live.data ? f.number(live.data.today.calls) : "—"}
              icon={PhoneCall}
              hint={
                live.data
                  ? live.data.callbacks_due > 0
                    ? t("callbacksDue", { n: f.number(live.data.callbacks_due) })
                    : t("answeredToday", { n: f.number(live.data.today.answered) })
                  : undefined
              }
            />
            <Stat
              href="/calendar"
              label={t("meetingsLabel")}
              value={f.number(data.meetings_booked ?? 0)}
              icon={CalendarCheck}
              hint={t("meetingsToday", { n: f.number(data.meetings_today ?? 0) })}
            />
          </>
        )}
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        {(!data || done < checklist.length) && (
        <Card className="lg:col-span-3">
          <CardHeader>
            <div className="flex items-start justify-between gap-3">
              <CardTitle>{t("setupTitle")}</CardTitle>
              {data && (
                <span className="shrink-0 rounded-md bg-accent-soft px-2 py-0.5 text-xs font-medium tabular text-accent">
                  {f.number(done)} / {f.number(checklist.length)}
                </span>
              )}
            </div>
            <CardDescription>{t("setupBody")}</CardDescription>
          </CardHeader>
          <CardContent>
            {!data ? (
              <div className="flex flex-col gap-3">
                {Array.from({ length: 6 }).map((_, i) => (
                  <Skeleton key={i} className="h-10" />
                ))}
              </div>
            ) : (
              <>
                <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-surface-muted">
                  <div className="h-full rounded-full bg-accent transition-all duration-700" style={{ width: `${(done / checklist.length) * 100}%` }} />
                </div>
                <ul className="flex flex-col">
                  {checklist.map(([key, ok]) => (
                    <li key={key}>
                      <Link
                        href={CHECK_LINKS[key] ?? "/"}
                        className="group -mx-2 flex items-center gap-3 rounded-lg px-2 py-2 transition hover:bg-surface-muted"
                      >
                        {ok ? <CheckCircle2 className="size-[18px] shrink-0 text-success" /> : <Circle className="size-[18px] shrink-0 text-border-strong" />}
                        <span className={ok ? "flex-1 text-sm text-muted line-through decoration-subtle/50" : "flex-1 text-sm"}>
                          {t(`check.${key}`)}
                        </span>
                        <Arrow className="size-4 text-subtle opacity-0 transition group-hover:opacity-100 group-focus-visible:opacity-100" />
                      </Link>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </CardContent>
        </Card>
        )}

        <div className={data && done === checklist.length ? "grid gap-4 sm:grid-cols-2 lg:col-span-5" : "flex flex-col gap-4 lg:col-span-2"}>
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between gap-3">
                <CardTitle>{t("pipeline")}</CardTitle>
                <Link href="/pipeline" aria-label={t("pipeline")} className="rounded-md p-1 text-subtle transition hover:bg-surface-hover hover:text-fg">
                  <Arrow className="size-4" aria-hidden />
                </Link>
              </div>
            </CardHeader>
            <CardContent className="flex flex-col gap-2.5">
              {!data
                ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-6" />)
                : data.stages.map((s) => (
                    <div key={s.id} className="flex items-center gap-3">
                      <span className="w-28 shrink-0 truncate text-[13px] text-muted">{stageLabel(s, locale)}</span>
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-muted">
                        <div className="h-full rounded-full bg-accent transition-all duration-700" style={{ width: `${(s.count / maxStage) * 100}%` }} />
                      </div>
                      <span className="w-8 text-end text-[13px] font-medium tabular">{f.number(s.count)}</span>
                    </div>
                  ))}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("providers")}</CardTitle>
              <CardDescription>{t("providersBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              {health.loading ? (
                <Skeleton className="h-16" />
              ) : health.data && health.data.some((p) => p.keys > 0) ? (
                (() => {
                  const used = health.data.filter((p) => p.keys > 0);
                  const worst = WORST.find((h) => used.some((p) => p.health === h)) ?? "unknown";
                  return (
                    <Link href="/integrations" className="flex items-center justify-between rounded-lg border border-border px-3 py-2.5 transition hover:bg-surface-muted">
                      <span className="text-sm">{t("keysCount", { n: f.number(used.reduce((a, p) => a + p.keys, 0)) })}</span>
                      <StatusDot status={worst} label={ti(`health.${worst}`)} />
                    </Link>
                  );
                })()
              ) : (
                <Link href="/integrations" className="flex items-center gap-3 rounded-lg bg-accent-soft p-3 text-sm font-medium text-accent transition hover:bg-accent hover:text-accent-fg">
                  <Sparkles className="size-4" /> {t("addKeys")}
                </Link>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
