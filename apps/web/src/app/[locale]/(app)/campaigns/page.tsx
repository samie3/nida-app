"use client";
import { CalendarDays, Megaphone, Pause, Play, Plus, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import { DaysLabel, STATUS_TONE, useCampaignActions } from "@/components/calls/campaign-shared";
import { CallingBanner, usePoll } from "@/components/calls/shared";
import type { Campaign, OrgCallStatus } from "@/components/calls/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { Link } from "@/i18n/navigation";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

export default function CampaignsPage() {
  const t = useTranslations("campaigns");
  const f = useFormat();
  const canEdit = useCan("agent");
  const { data, loading, reload } = useApi<Campaign[]>("/campaigns");
  const status = useApi<OrgCallStatus>("/calls-status");
  usePoll(() => (reload(), status.reload()), 10000);
  const { act, busy } = useCampaignActions(reload);

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={
          canEdit && (
            <Link href="/campaigns/new" className={buttonVariants()}>
              <Plus /> {t("new")}
            </Link>
          )
        }
      />
      {status.data && <CallingBanner status={status.data} className="mb-5" />}
      {loading && !data ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-48 rounded-[var(--radius-card)]" />
          ))}
        </div>
      ) : !data?.length ? (
        <Card>
          <EmptyState
            icon={Megaphone}
            title={t("emptyTitle")}
            description={t("emptyBody")}
            action={
              canEdit && (
                <Link href="/campaigns/new" className={buttonVariants()}>
                  <Plus /> {t("new")}
                </Link>
              )
            }
          />
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {data.map((c) => {
            const s = c.stats;
            const finished = s.done + s.failed + s.canceled;
            const callable = Math.max(1, s.total - s.blocked);
            return (
              <Card key={c.id} className="group flex flex-col gap-4 p-5 transition hover:border-border-strong hover:shadow-pop animate-fade-in">
                <div className="flex items-start justify-between gap-3">
                  <Link href={`/campaigns/${c.id}`} className="min-w-0">
                    <p className="truncate text-[15px] font-semibold group-hover:text-accent">{c.name}</p>
                    <p className="mt-0.5 text-xs text-muted">{t(`purpose.${c.purpose}`)}</p>
                  </Link>
                  <Badge tone={STATUS_TONE[c.status] ?? "neutral"} icon={statusIcon(c.status)} className="shrink-0">
                    {c.status === "paused" && c.paused_reason && t.has(`pausedReason.${c.paused_reason}`) ? t(`pausedReason.${c.paused_reason}`) : t(`status.${c.status}`)}
                  </Badge>
                </div>
                <div className="flex flex-col gap-1.5">
                  <div className="flex flex-wrap justify-between gap-x-3 gap-y-1 text-xs text-muted">
                    <span className="font-medium text-fg tabular">{t("progress", { done: f.number(finished), total: f.number(s.total - s.blocked) })}</span>
                    <span>
                      {t("todayCalls", { n: f.number(s.calls_today) })} · {t("answeredToday", { n: f.number(s.answered_today) })}
                    </span>
                  </div>
                  <div className="flex h-1.5 gap-px overflow-hidden rounded-full bg-surface-muted">
                    <div className="h-full bg-success transition-all duration-700" style={{ width: `${(s.done / callable) * 100}%` }} />
                    <div className="h-full bg-accent/70 transition-all duration-700" style={{ width: `${((s.calling + s.callback) / callable) * 100}%` }} />
                    <div className="h-full bg-danger/60 transition-all duration-700" style={{ width: `${((s.failed + s.canceled) / callable) * 100}%` }} />
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
                  <span className="flex items-center gap-1.5">
                    <CalendarDays className="size-3.5" /> <DaysLabel days={c.days} /> · <span dir="ltr">{t("window", { start: c.window_start, end: c.window_end })}</span>
                  </span>
                  {s.blocked > 0 && <span>{t("blocked")}: {f.number(s.blocked)}</span>}
                </div>
                {canEdit && (
                  <div className="-mx-5 -mb-5 mt-auto flex gap-2 border-t border-border bg-bg/40 px-5 py-3 rounded-b-[calc(var(--radius-card)-1px)]">
                    {c.status === "running" ? (
                      <Button variant="secondary" size="sm" loading={busy === c.id} onClick={() => act(c, "pause")}>
                        <Pause /> {t("pause")}
                      </Button>
                    ) : (
                      c.status !== "completed" && (
                        <Button size="sm" loading={busy === c.id} onClick={() => act(c, "start")}>
                          <Play /> {t("start")}
                        </Button>
                      )
                    )}
                    <Link
                      href={`/campaigns/${c.id}`}
                      className={buttonVariants({ variant: "ghost", size: "icon", className: "ms-auto" })}
                      aria-label={t("leads")}
                      data-tip={t("leads")}
                    >
                      <Users />
                    </Link>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </>
  );
}
