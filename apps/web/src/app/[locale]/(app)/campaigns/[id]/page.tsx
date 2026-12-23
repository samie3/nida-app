"use client";
import { ArrowLeft, ArrowRight, ArrowUpRight, ChevronLeft, ChevronRight, Megaphone, Pause, Play, Trash2, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import * as React from "react";
import { CampaignEdit } from "@/components/calls/campaign-edit";
import { DaysLabel, STATUS_TONE, useCampaignActions } from "@/components/calls/campaign-shared";
import { OutcomeBadge, usePoll } from "@/components/calls/shared";
import type { Campaign, LeadRow } from "@/components/calls/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

/** Where each block reason is fixed (blocked leads are re-checked when the campaign starts again). */
const BLOCK_FIX: Record<string, string> = {
  no_consent: "/leads?consent=false",
  no_phone: "/leads?no_phone=1",
  dnc: "/settings?tab=calls#compliance",
  opted_out: "/settings?tab=calls#compliance",
};

const LEAD_TONE: Record<string, "neutral" | "accent" | "success" | "warning" | "danger"> = {
  pending: "neutral",
  calling: "accent",
  done: "success",
  callback: "accent",
  failed: "danger",
  blocked: "warning",
  canceled: "neutral",
};
const PAGE = 50;

export default function CampaignDetailPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations("campaigns");
  const f = useFormat();
  const locale = useLocale();
  const router = useRouter();
  const canEdit = useCan("agent");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const tc = useTranslations("common");
  const { data: c, error, reload } = useApi<Campaign>(`/campaigns/${id}`);
  const [filter, setFilter] = React.useState("");
  const [page, setPage] = React.useState(1);
  const q = new URLSearchParams({ page: String(page), page_size: String(PAGE) });
  if (filter) q.set("status", filter);
  const leads = useApi<{ items: LeadRow[]; total: number }>(`/campaigns/${id}/leads?${q}`);
  usePoll(() => (reload(), leads.reload()), 8000, c?.status === "running");
  const { act, busy } = useCampaignActions(() => (reload(), leads.reload()));
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;
  const tpg = useTranslations("pager");
  const Prev = locale === "ar" ? ChevronRight : ChevronLeft;
  const Next = locale === "ar" ? ChevronLeft : ChevronRight;

  if (error)
    return (
      <Card>
        <EmptyState icon={Megaphone} title={errorText(new ApiError(404, error))} action={<Link href="/campaigns">{t("back")}</Link>} />
      </Card>
    );
  if (!c)
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-28" />
        <Skeleton className="h-96" />
      </div>
    );

  const s = c.stats;
  const keys = ["pending", "calling", "callback", "done", "failed", "blocked"] as const;
  const pages = leads.data ? Math.max(1, Math.ceil(leads.data.total / PAGE)) : 1;

  return (
    <div className="flex flex-col gap-5">
      <Link href="/campaigns" className="inline-flex w-fit items-center gap-1.5 text-sm text-muted transition hover:text-fg">
        <Back className="size-4" /> {t("back")}
      </Link>

      <Card className="flex flex-col gap-4 p-5 sm:p-6 animate-slide-up">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-xl font-semibold tracking-tight sm:text-2xl">{c.name}</h1>
              <Badge tone={STATUS_TONE[c.status] ?? "neutral"} icon={statusIcon(c.status)}>
                {t(`status.${c.status}`)}
              </Badge>
            </div>
            <p className="mt-1 text-sm text-muted">
              {t(`purpose.${c.purpose}`)} · <DaysLabel days={c.days} /> · <span dir="ltr">{t("window", { start: c.window_start, end: c.window_end })}</span>
            </p>
            {c.reason && <p className="mt-1 text-sm text-muted">«{c.reason}»</p>}
          </div>
          {canEdit && (
            <div className="flex flex-wrap gap-2">
              {c.status !== "completed" && c.status !== "archived" && <CampaignEdit campaign={c} onSaved={reload} />}
              {c.status === "running" ? (
                <Button variant="secondary" loading={busy === c.id} onClick={() => act(c, "pause")}>
                  <Pause /> {t("pause")}
                </Button>
              ) : (
                c.status !== "completed" && (
                  <Button loading={busy === c.id} onClick={() => act(c, "start")}>
                    <Play /> {t("start")}
                  </Button>
                )
              )}
              {canAdmin && c.status !== "running" && (
                <ConfirmButton
                  size="icon"
                  aria-label={tc("delete")}
                  onConfirm={async () => {
                    try {
                      await api(`/campaigns/${c.id}`, { method: "DELETE" });
                      toast(tc("deleted"));
                      router.replace("/campaigns");
                    } catch (e) {
                      toast(errorText(e), "error");
                    }
                  }}
                >
                  <Trash2 />
                </ConfirmButton>
              )}
            </div>
          )}
        </div>
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
          {keys.map((k) => (
            <div key={k} className="rounded-2xl bg-surface-muted px-3 py-2.5">
              <p className="text-xs text-muted">{t(k)}</p>
              <p className="text-xl font-semibold tabular">{f.number(s[k])}</p>
            </div>
          ))}
        </div>
        {s.blocked > 0 && Object.keys(s.blocked_reasons).length > 0 && (
          <div className="flex flex-wrap gap-2 text-xs">
            {Object.entries(s.blocked_reasons).map(([r, n]) => {
              const label = (
                <>
                  {t.has(`blockedReasons.${r}`) ? t(`blockedReasons.${r}`) : r}: {f.number(n)}
                </>
              );
              const href = BLOCK_FIX[r];
              return href ? (
                <Link key={r} href={href} className="rounded-full transition hover:opacity-80">
                  <Badge tone="warning">
                    {label} <ArrowUpRight className="size-3 rtl:-scale-x-100" aria-hidden />
                  </Badge>
                </Link>
              ) : (
                <Badge key={r} tone="warning">
                  {label}
                </Badge>
              );
            })}
          </div>
        )}
      </Card>

      <div className="flex flex-col gap-3">
        <Tabs
          label={t("leads")}
          value={filter || "all"}
          onChange={(v) => (setFilter(v === "all" ? "" : v), setPage(1))}
          items={[{ value: "all", label: t("allStatuses"), count: s.total }, ...keys.map((k) => ({ value: k, label: t(k), count: s[k] }))]}
        />
        <Card>
          {leads.loading && !leads.data ? (
            <div className="p-5">
              <SkeletonRows rows={5} />
            </div>
          ) : !leads.data?.items.length ? (
            <EmptyState icon={Users} title={t("noLeads")} />
          ) : (
            <>
              <ul className="divide-y divide-[var(--border)]">
                {leads.data.items.map((l) => (
                  <li key={l.id}>
                    <Link href={`/leads/${l.contact_id}`} className="flex flex-wrap items-center gap-3 px-5 py-3 transition hover:bg-surface-muted">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium">{l.full_name || "—"}</p>
                        <p className="text-xs text-subtle">
                          <Phone value={l.phone} />
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                        {l.attempts > 0 && (
                          <span>
                            {t("attempts")}: {f.number(l.attempts)}
                          </span>
                        )}
                        {l.next_attempt_at && l.status === "pending" && (
                          <span>
                            {t("nextAttempt")}: {f.dateTime(l.next_attempt_at)}
                          </span>
                        )}
                        <OutcomeBadge outcome={l.last_outcome} />
                        <Badge tone={LEAD_TONE[l.status] ?? "neutral"} icon={statusIcon(l.status)}>
                          {l.status === "blocked" && l.block_reason && t.has(`blockedReasons.${l.block_reason}`)
                            ? t(`blockedReasons.${l.block_reason}`)
                            : t.has(l.status)
                              ? t(l.status)
                              : l.status}
                        </Badge>
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
              {pages > 1 && (
                <div className="flex items-center justify-end gap-2 border-t border-border px-5 py-3">
                  <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label={tpg("prev")} data-tip={tpg("prev")}>
                    <Prev />
                  </Button>
                  <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label={tpg("next")} data-tip={tpg("next")}>
                    <Next />
                  </Button>
                </div>
              )}
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
