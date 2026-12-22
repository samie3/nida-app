"use client";
import { CalendarClock, CalendarX2, ChevronLeft, ChevronRight, Headphones, History, Megaphone, PhoneCall, PhoneOff, Radio, Search, Smartphone } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { CallIntelligencePanel } from "@/components/calls/call-intelligence-panel";
import { QuickOnboardingStrip } from "@/components/shell/quick-onboarding-strip";
import { CallingBanner, CallStatusBadge, DirectionIcon, OutcomeBadge, useDuration, useNow, usePoll } from "@/components/calls/shared";
import { StopAllButton } from "@/components/calls/stop-all";
import { SuperviseSheet } from "@/components/calls/supervise-sheet";
import type { CallPage, CallRow, Callback, LiveBoard } from "@/components/calls/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type Tab = "live" | "history" | "callbacks";
const PAGE_SIZE = 25;
const OUTCOMES = ["interested", "meeting", "callback", "not_interested", "opt_out", "wrong_number", "other"];

function Who({ c }: { c: CallRow }) {
  const t = useTranslations("calls");
  return (
    <div className="flex min-w-0 items-center gap-3">
      <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent">
        <DirectionIcon direction={c.direction} className="text-accent" />
      </div>
      <div className="min-w-0">
        <p className="truncate font-medium">{c.contact_name || t("unknownCaller")}</p>
        <p className="truncate text-xs text-subtle">
          <Phone value={c.remote_number} />
        </p>
      </div>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-1 rounded-2xl bg-surface-muted px-4 py-3">
      <span className="text-xs text-muted">{label}</span>
      <span className="text-2xl font-semibold tabular tracking-tight">{value}</span>
    </div>
  );
}

function LiveTab() {
  const t = useTranslations("calls");
  const tn = useTranslations("fix");
  const f = useFormat();
  const dur = useDuration();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, loading, error, reload } = useApi<LiveBoard>("/calls/live");
  usePoll(reload, 3000);
  const now = useNow(1000);
  const [watching, setWatching] = React.useState<CallRow | null>(null);

  if (error && !data) return <Card className="p-6 text-sm text-danger">{errorText(error)}</Card>;
  if (loading && !data) return <Card className="p-6"><SkeletonRows rows={3} /></Card>;
  if (!data) return null;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <CallingBanner status={data.status} className="flex-1" />
        <StopAllButton status={data.status} onChange={reload} />
      </div>
      <QuickOnboardingStrip />
      <CallIntelligencePanel mode="compact" canEdit={canEdit} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label={t("todayCalls")} value={f.number(data.today.calls)} />
        <Stat label={t("todayAnswered")} value={f.number(data.today.answered)} />
        <Stat label={t("runningCampaigns")} value={f.number(data.running_campaigns)} />
        <Stat label={t("callbacksDue")} value={f.number(data.callbacks_due)} />
      </div>
      <Card>
        <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
          <p className="flex items-center gap-2 text-sm font-semibold">
            <Radio className="size-4 text-success" /> {t("liveNow")}
            <Badge>{f.number(data.calls.length)}</Badge>
          </p>
          <span className="text-xs text-subtle">{t("refreshing")}</span>
        </div>
        {data.calls.length === 0 ? (
          <EmptyState
            icon={PhoneCall}
            title={t("noLiveTitle")}
            description={t("noLiveBody")}
            action={
              <Link href="/campaigns" className={buttonVariants({ variant: "secondary", size: "sm" })}>
                <Megaphone /> {tn("campaigns")}
              </Link>
            }
          />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.calls.map((c) => {
              const since = c.answered_at ?? c.started_at ?? c.created_at;
              return (
                <li key={c.id} className="flex flex-wrap items-center gap-3 px-5 py-3.5 animate-fade-in">
                  <Link href={`/calls/${c.id}`} className="min-w-0 flex-1">
                    <Who c={c} />
                  </Link>
                  <div className="flex items-center gap-3">
                    {c.campaign_name && <span className="hidden text-xs text-muted sm:inline">{c.campaign_name}</span>}
                    <CallStatusBadge status={c.status} />
                    <span className="w-14 text-end text-sm tabular text-muted">{dur((now - new Date(since).getTime()) / 1000)}</span>
                    {canEdit && c.status === "in_progress" && (
                      <Button size="icon" variant="secondary" onClick={() => setWatching(c)} aria-label={t("listenLive")}>
                        <Headphones />
                      </Button>
                    )}
                    {canEdit && (
                      <ConfirmButton
                        size="icon"
                        variant="danger-soft"
                        aria-label={t("hangup")}
                        onConfirm={async () => {
                          try {
                            await api(`/calls/${c.id}/hangup`, { method: "POST" });
                            toast(t("hungUp"));
                            reload();
                          } catch (e) {
                            toast(errorText(e), "error");
                          }
                        }}
                      >
                        <PhoneOff />
                      </ConfirmButton>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
      <SuperviseSheet call={watching} onClose={() => setWatching(null)} />
    </div>
  );
}

function HistoryTab() {
  const t = useTranslations("calls");
  const tn = useTranslations("fix");
  const f = useFormat();
  const dur = useDuration();
  const locale = useLocale();
  const router = useRouter();
  const [direction, setDirection] = React.useState("");
  const [outcome, setOutcome] = React.useState("");
  const [page, setPage] = React.useState(1);
  const params = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
  if (direction) params.set("direction", direction);
  if (outcome) params.set("outcome", outcome);
  const { data, loading } = useApi<CallPage>(`/calls?${params}`);
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const filtered = Boolean(direction || outcome);
  const tpg = useTranslations("pager");
  const Prev = locale === "ar" ? ChevronRight : ChevronLeft;
  const Next = locale === "ar" ? ChevronLeft : ChevronRight;

  return (
    <Card>
      <div className="flex flex-wrap gap-2 border-b border-border p-3 sm:p-4">
        <Select aria-label={t("allDirections")} value={direction} onChange={(e) => (setDirection(e.target.value), setPage(1))} className="w-auto">
          <option value="">{t("allDirections")}</option>
          <option value="out">{t("direction.out")}</option>
          <option value="in">{t("direction.in")}</option>
        </Select>
        <Select aria-label={t("allOutcomes")} value={outcome} onChange={(e) => (setOutcome(e.target.value), setPage(1))} className="w-auto">
          <option value="">{t("allOutcomes")}</option>
          {OUTCOMES.map((o) => (
            <option key={o} value={o}>
              {t(`outcome.${o}`)}
            </option>
          ))}
        </Select>
      </div>
      {loading && !data ? (
        <div className="p-5">
          <SkeletonRows rows={6} />
        </div>
      ) : !data?.items.length ? (
        filtered ? (
          <EmptyState icon={Search} title={t("noMatch")} />
        ) : (
          <EmptyState
            icon={History}
            title={t("noHistoryTitle")}
            description={t("noHistoryBody")}
            action={
              <div className="flex flex-wrap justify-center gap-2">
                <Link href="/campaigns/new" className={buttonVariants({ size: "sm" })}>
                  <Megaphone /> {tn("newCampaign")}
                </Link>
                <Link href="/phones" className={buttonVariants({ variant: "secondary", size: "sm" })}>
                  <Smartphone /> {tn("testCall")}
                </Link>
              </div>
            }
          />
        )
      ) : (
        <>
          <table className={`hidden w-full text-sm md:table transition-opacity ${loading ? "opacity-60" : ""}`}>
            <thead>
              <tr className="border-b border-border text-xs text-subtle">
                <th className="px-5 py-3 text-start font-medium">{t("who")}</th>
                <th className="px-3 py-3 text-start font-medium">{t("result")}</th>
                <th className="px-3 py-3 text-start font-medium">{t("campaign")}</th>
                <th className="px-3 py-3 text-end font-medium">{t("length")}</th>
                <th className="px-5 py-3 text-end font-medium">{t("when")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {data.items.map((c) => (
                <tr key={c.id} onClick={() => router.push(`/calls/${c.id}`)} className="cursor-pointer transition hover:bg-surface-muted">
                  <td className="px-5 py-3">
                    <Link href={`/calls/${c.id}`} onClick={(e) => e.stopPropagation()}>
                      <Who c={c} />
                    </Link>
                  </td>
                  <td className="px-3 py-3">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <CallStatusBadge status={c.status} />
                      <OutcomeBadge outcome={c.outcome} />
                    </div>
                  </td>
                  <td className="max-w-48 truncate px-3 py-3 text-muted">{c.campaign_name ?? "—"}</td>
                  <td className="px-3 py-3 text-end tabular text-muted">{c.duration_seconds ? dur(c.duration_seconds) : "—"}</td>
                  <td className="px-5 py-3 text-end text-muted" title={f.dateTime(c.created_at)}>
                    {f.ago(c.created_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="divide-y divide-[var(--border)] md:hidden">
            {data.items.map((c) => (
              <li key={c.id}>
                <Link href={`/calls/${c.id}`} className="flex items-center gap-3 px-4 py-3.5 active:bg-surface-muted">
                  <div className="min-w-0 flex-1">
                    <Who c={c} />
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <div className="flex items-center gap-1">
                      <OutcomeBadge outcome={c.outcome} compact />
                      <CallStatusBadge status={c.status} />
                    </div>
                    <span className="text-xs text-subtle">{f.ago(c.created_at)}</span>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
          {pages > 1 && (
            <div className="flex items-center justify-between border-t border-border px-5 py-3 text-sm">
              <span className="text-muted">{t("pageOf", { page: f.number(page), pages: f.number(pages) })}</span>
              <div className="flex gap-2">
                <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label={tpg("prev")} data-tip={tpg("prev")}>
                  <Prev />
                </Button>
                <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label={tpg("next")} data-tip={tpg("next")}>
                  <Next />
                </Button>
              </div>
            </div>
          )}
        </>
      )}
    </Card>
  );
}

function CallbacksTab() {
  const t = useTranslations("calls");
  const f = useFormat();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const tc = useTranslations("common");
  const { data, loading, reload } = useApi<Callback[]>("/callbacks?status=pending");
  const now = useNow(30000);
  if (loading && !data) return <Card className="p-6"><SkeletonRows rows={4} /></Card>;
  if (!data?.length)
    return (
      <Card>
        <EmptyState icon={CalendarClock} title={t("noCallbacksTitle")} description={t("noCallbacksBody")} />
      </Card>
    );
  return (
    <Card>
      <ul className="divide-y divide-[var(--border)]">
        {data.map((cb) => {
          const overdue = new Date(cb.due_at).getTime() <= now;
          return (
            <li key={cb.id} className="flex flex-wrap items-center gap-3 px-5 py-4">
              <div className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                <CalendarClock className="size-5" />
              </div>
              <div className="min-w-0 flex-1">
                <Link href={`/leads/${cb.contact_id}`} className="font-medium hover:underline">
                  {cb.contact_name || t("unknownCaller")}
                </Link>
                <p className="text-xs text-subtle">
                  <Phone value={cb.phone} />
                  {cb.requested_text && <span> · {t("requested")}: «{cb.requested_text}»</span>}
                </p>
              </div>
              <div className="flex items-center gap-3">
                <div className="text-end">
                  <p className={`text-sm font-medium ${overdue ? "text-warning" : ""}`}>{f.dateTime(cb.due_at)}</p>
                  <p className="text-xs text-subtle">{t.has(`source.${cb.source}`) ? t(`source.${cb.source}`) : cb.source}</p>
                </div>
                {canEdit && (
                  <ConfirmButton
                    size="icon"
                    aria-label={t("removeCallback")}
                    onConfirm={async () => {
                      try {
                        await api(`/callbacks/${cb.id}`, { method: "DELETE" });
                        toast(tc("deleted"));
                        reload();
                      } catch (e) {
                        toast(errorText(e), "error");
                      }
                    }}
                  >
                    <CalendarX2 />
                  </ConfirmButton>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function CallsInner() {
  const t = useTranslations("calls");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tabs: Tab[] = ["live", "history", "callbacks"];
  const tab = (tabs.includes(params.get("tab") as Tab) ? params.get("tab") : "live") as Tab;
  const ICONS = { live: Radio, history: History, callbacks: CalendarClock };
  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <div className="mb-5">
        <Tabs
          label={t("title")}
          value={tab}
          onChange={(v) => router.replace(`${pathname}?tab=${v}`, { scroll: false })}
          items={tabs.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))}
        />
      </div>
      <div key={tab} className="animate-fade-in">
        {tab === "live" && <LiveTab />}
        {tab === "history" && <HistoryTab />}
        {tab === "callbacks" && <CallbacksTab />}
      </div>
    </>
  );
}

export default function CallsPage() {
  return (
    <React.Suspense>
      <CallsInner />
    </React.Suspense>
  );
}
