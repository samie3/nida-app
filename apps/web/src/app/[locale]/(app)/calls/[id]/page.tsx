"use client";
import { ArrowLeft, ArrowRight, Bot, FileText, Headphones, ListChecks, PhoneOff, Sparkles, User, Volume2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import * as React from "react";
import { CallStatusBadge, DirectionIcon, OutcomeBadge, usePoll, useDuration } from "@/components/calls/shared";
import { ACTIVE, type CallDetail } from "@/components/calls/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { FixHint } from "@/components/ui/fix-hint";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const AI_ROLES = new Set(["agent", "assistant", "ai", "bot"]);

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2.5 text-sm">
      <span className="text-muted">{label}</span>
      <span className="text-end">{children}</span>
    </div>
  );
}

export default function CallDetailPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations("calls");
  const f = useFormat();
  const dur = useDuration();
  const locale = useLocale();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const { data: c, error, reload } = useApi<CallDetail>(`/calls/${id}`);
  const active = c ? ACTIVE.includes(c.status) : false;
  usePoll(reload, 4000, Boolean(c && (active || c.ai_status === "pending")));
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  if (error)
    return (
      <Card>
        <EmptyState
          icon={FileText}
          title={errorText(new ApiError(404, error))}
          action={
            <Link href="/calls?tab=history" className="text-sm font-medium text-accent hover:underline">
              {t("back")}
            </Link>
          }
        />
      </Card>
    );
  if (!c)
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-24" />
        <div className="grid gap-4 lg:grid-cols-3">
          <Skeleton className="h-80 lg:col-span-2" />
          <Skeleton className="h-80" />
        </div>
      </div>
    );

  return (
    <div className="flex flex-col gap-5">
      <Link href="/calls?tab=history" className="inline-flex w-fit items-center gap-1.5 text-sm text-muted transition hover:text-fg">
        <Back className="size-4" /> {t("back")}
      </Link>

      <Card className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:p-6 animate-slide-up">
        <div className="flex size-14 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
          <DirectionIcon direction={c.direction} className="size-6 text-accent" />
        </div>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-xl font-semibold tracking-tight sm:text-2xl">{c.contact_name || t("unknownCaller")}</h1>
          <p className="mt-0.5 flex flex-wrap items-center gap-2 text-sm text-muted">
            <Phone value={c.remote_number} />
            <span>·</span>
            <span>{t(`direction.${c.direction}`)}</span>
            <span>·</span>
            <span>{f.dateTime(c.created_at)}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CallStatusBadge status={c.status} />
          <OutcomeBadge outcome={c.outcome} />
          {c.sentiment && t.has(`sentiment.${c.sentiment}`) && <Badge>{t(`sentiment.${c.sentiment}`)}</Badge>}
          {c.duration_seconds > 0 && <Badge className="tabular">{dur(c.duration_seconds)}</Badge>}
          {active && canEdit && (
            <ConfirmButton
              size="sm"
              variant="danger-soft"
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
              <PhoneOff /> {t("hangup")}
            </ConfirmButton>
          )}
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-3 lg:items-start">
        <div className="flex flex-col gap-5 lg:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Volume2 className="size-4 text-accent" /> {t("recording")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {c.has_recording ? (
                <div className="flex flex-col gap-2">
                  {/* Range requests go through the web proxy so seeking works. */}
                  <audio controls preload="metadata" src={`/api/calls/${c.id}/recording`} className="w-full" />
                  {c.recording_channels === 2 && (
                    <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-subtle" aria-label={t("stereoLegend")}>
                      <Headphones className="size-3.5" aria-hidden />
                      <span className="inline-flex items-center gap-1">
                        <User className="size-3.5" aria-hidden /> {t("earLeft")}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Bot className="size-3.5" aria-hidden /> {t("earRight")}
                      </span>
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-sm text-muted">{t("noRecording")}</p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <FileText className="size-4 text-accent" /> {t("transcript")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {!c.transcript.length ? (
                <p className="text-sm text-muted">{t("noTranscript")}</p>
              ) : (
                <ol className="flex flex-col gap-3">
                  {c.transcript.map((line, i) => {
                    const ai = AI_ROLES.has(line.role);
                    const system = line.role === "system";
                    return (
                      <li key={i} className={cn("flex gap-2.5", ai && "flex-row-reverse", system && "justify-center")}>
                        {!system && (
                          <div
                            className={cn(
                              "flex size-7 shrink-0 items-center justify-center rounded-full",
                              ai ? "bg-accent text-accent-fg" : "bg-surface-muted text-muted",
                            )}
                            aria-hidden
                          >
                            {ai ? <Bot className="size-3.5" /> : <User className="size-3.5" />}
                          </div>
                        )}
                        <div
                          className={cn(
                            "max-w-[85%] rounded-2xl px-3.5 py-2 text-sm leading-relaxed",
                            system ? "bg-transparent text-xs text-subtle" : ai ? "bg-accent-soft" : "bg-surface-muted",
                          )}
                        >
                          {!system && (
                            <p className="mb-0.5 text-[11px] font-medium text-muted">
                              {t.has(`speaker.${line.role}`) ? t(`speaker.${line.role}`) : line.role}
                            </p>
                          )}
                          <p dir="auto" className="whitespace-pre-wrap">
                            {line.text}
                          </p>
                        </div>
                      </li>
                    );
                  })}
                </ol>
              )}
            </CardContent>
          </Card>
        </div>

        <div className="flex flex-col gap-5">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="size-4 text-accent" /> {t("summary")}
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {c.summary ? (
                <p dir="auto" className="text-sm leading-relaxed">
                  {c.summary}
                </p>
              ) : (
                <SummaryState c={c} />
              )}
              {c.next_step && (
                <div className="rounded-xl bg-surface-muted p-3">
                  <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-muted">
                    <ListChecks className="size-3.5" /> {t("nextStep")}
                  </p>
                  <p dir="auto" className="text-sm">
                    {c.next_step}
                  </p>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("details")}</CardTitle>
            </CardHeader>
            <CardContent className="divide-y divide-[var(--border)]">
              {c.campaign_name && (
                <Row label={t("campaign")}>
                  {c.campaign_id ? (
                    <Link href={`/campaigns/${c.campaign_id}`} className="hover:underline">
                      {c.campaign_name}
                    </Link>
                  ) : (
                    c.campaign_name
                  )}
                </Row>
              )}
              {c.line_name && <Row label={t("line")}>{c.line_name}</Row>}
              {c.hangup_by && <Row label={t("endReason")}>{t(`hangupBy.${c.hangup_by}`)}</Row>}
              {c.transferred_to && <Row label={t("transferredTo")}>{c.transferred_to}</Row>}
              {c.contact_id && (
                <Row label="">
                  <Link href={`/leads/${c.contact_id}`} className="font-medium text-accent hover:underline">
                    {t("openContact")}
                  </Link>
                </Row>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

/** Why there is no summary, with the fix when there is one (no AI key = add one). */
function SummaryState({ c }: { c: CallDetail }) {
  const t = useTranslations("calls");
  if (c.ai_status === "pending") return <p className="text-sm text-muted">{t("summaryPending")}</p>;
  if (!c.answered_at) return <p className="text-sm text-muted">{t("summaryNone")}</p>;
  if (c.ai_error?.startsWith("llm:") && c.ai_error.includes("AllProvidersFailed"))
    return (
      <FixHint href="/integrations" action={t("summaryAddKey")} compact>
        {t("summaryNoKeys")}
      </FixHint>
    );
  if (c.ai_status === "failed") return <p className="text-sm text-muted">{t("summaryFailed")}</p>;
  return <p className="text-sm text-muted">{t("summaryEmpty")}</p>;
}
