"use client";
import { Check, Eye, GraduationCap, MessageSquareQuote, RefreshCw, Sparkles, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { Bar, LoadError, Section, useSmartSettings } from "./shared";
import type { AgentLite, Coaching, ShadowCall, ShadowRow, Suggestion } from "./types";

const STAT_KEYS = ["calls", "reached", "won", "lost", "answer_rate"] as const;

function SuggestionCard({
  s,
  canEdit,
  agentId,
  onAccept,
  onDismiss,
}: {
  s: Suggestion;
  canEdit: boolean;
  agentId: string;
  onAccept: () => Promise<void>;
  onDismiss: () => Promise<void>;
}) {
  const t = useTranslations("smart.coaching");
  const f = useFormat();
  const [busy, setBusy] = React.useState<"accept" | "dismiss" | null>(null);
  const run = async (which: "accept" | "dismiss") => {
    setBusy(which);
    try {
      await (which === "accept" ? onAccept() : onDismiss());
    } finally {
      setBusy(null);
    }
  };
  return (
    <li className={cn("flex flex-col gap-3 rounded-2xl border border-border p-4 transition-opacity", s.status !== "pending" && "opacity-70")}>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="accent">{s.kind === "objection" ? t("kind.objection") : t("kind.instruction")}</Badge>
        {s.status === "accepted" && (
          <Badge tone="success">
            <Check className="size-3" aria-hidden /> {t("accepted", { v: f.number(s.applied_version ?? 0) })}
          </Badge>
        )}
        {s.status === "dismissed" && <Badge>{t("dismissed")}</Badge>}
      </div>
      {s.kind === "objection" ? (
        <div className="grid gap-2 sm:grid-cols-2">
          <div className="rounded-xl bg-surface-muted p-3">
            <p className="text-[11px] font-medium text-subtle">{t("objection")}</p>
            <p className="mt-1 text-sm" dir="auto">
              “{s.objection}”
            </p>
          </div>
          <div className="rounded-xl bg-accent-soft p-3">
            <p className="text-[11px] font-medium text-accent">{t("answer")}</p>
            <p className="mt-1 text-sm" dir="auto">
              {s.answer}
            </p>
          </div>
        </div>
      ) : (
        <div className="rounded-xl bg-accent-soft p-3">
          <p className="text-[11px] font-medium text-accent">{t("instruction")}</p>
          <p className="mt-1 text-sm" dir="auto">
            {s.text}
          </p>
        </div>
      )}
      {s.reason && (
        <p className="text-xs text-muted" dir="auto">
          <span className="font-medium">{t("why")}:</span> {s.reason}
        </p>
      )}
      {canEdit && s.status === "pending" && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => run("accept")} loading={busy === "accept"} disabled={!agentId || busy !== null} title={!agentId ? t("pickAgent") : undefined}>
            <Check aria-hidden /> {t("accept")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => run("dismiss")} loading={busy === "dismiss"} disabled={busy !== null}>
            <X aria-hidden /> {t("dismiss")}
          </Button>
        </div>
      )}
    </li>
  );
}

function Report({ r, agentId, onChange }: { r: Coaching; agentId: string; onChange: (r: Coaching) => void }) {
  const t = useTranslations("smart.coaching");
  const f = useFormat();
  const toast = useToast();
  const errText = useErrorText();
  const isAdmin = useCan("admin");
  const maxLost = Math.max(1, ...r.lost_reasons.map((x) => x.count));
  const statValue = (k: (typeof STAT_KEYS)[number]) => {
    const v = r.stats[k];
    if (v === null || v === undefined) return "—";
    return k === "answer_rate" ? f.percent(v) : f.number(v);
  };
  const accept = async (s: Suggestion) => {
    try {
      const res = await api<{ agent_version: number; report: Coaching }>(`/smart/coaching/${r.id}/suggestions/${s.id}/accept`, {
        method: "POST",
        body: { agent_id: agentId },
      });
      onChange(res.report);
      toast(t("accepted", { v: f.number(res.agent_version) }));
    } catch (e) {
      toast(errText(e), "error");
    }
  };
  const dismiss = async (s: Suggestion) => {
    try {
      onChange(await api<Coaching>(`/smart/coaching/${r.id}/suggestions/${s.id}/dismiss`, { method: "POST" }));
    } catch (e) {
      toast(errText(e), "error");
    }
  };
  return (
    <div className="flex flex-col gap-5 animate-fade-in">
      <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <span className="tabular">{t("period", { from: f.date(r.period_start), to: f.date(r.period_end) })}</span>
        {r.mode === "basic" && <Badge tone="warning">{t("basic")}</Badge>}
        {r.source === "user" && <Badge>{t("manual")}</Badge>}
      </div>
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {STAT_KEYS.map((k) => (
          <div key={k} className="rounded-2xl bg-surface-muted px-3 py-2.5">
            <dt className="text-[11px] text-muted">{t(`stats.${k}`)}</dt>
            <dd className={cn("mt-0.5 text-lg font-semibold tabular", k === "won" && "text-success", k === "lost" && "text-danger")}>{statValue(k)}</dd>
          </div>
        ))}
      </dl>
      {r.mode === "basic" && <p className="rounded-xl bg-warning-soft px-3 py-2 text-xs text-warning">{t("basicNote")}</p>}
      {r.summary && (
        <p className="text-sm leading-relaxed" dir="auto">
          {r.summary}
        </p>
      )}
      <div className="flex flex-col gap-3">
        <h4 className="text-sm font-semibold">{t("lostReasons")}</h4>
        {r.lost_reasons.length === 0 ? (
          <p className="text-sm text-subtle">{t("noLost")}</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {r.lost_reasons.map((x) => (
              <li key={x.reason} className="flex flex-col gap-1.5">
                <div className="flex items-center justify-between gap-3 text-sm">
                  <span className="font-medium" dir="auto">
                    {t.has(`reasons.${x.reason}`) ? t(`reasons.${x.reason}` as "reasons.price") : x.reason}
                  </span>
                  <span className="tabular text-muted">{f.number(x.count)}</span>
                </div>
                <Bar value={x.count / maxLost} tone="danger" />
                {x.example && (
                  <p className="flex gap-1.5 text-xs text-subtle" dir="auto">
                    <MessageSquareQuote className="size-3.5 shrink-0" aria-hidden /> “{x.example}”
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="flex flex-col gap-3">
        <h4 className="text-sm font-semibold">{t("suggestions")}</h4>
        {r.suggestions.length === 0 ? (
          <p className="text-sm text-subtle">{t("noSuggestions")}</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {r.suggestions.map((s) => (
              <SuggestionCard key={s.id} s={s} canEdit={isAdmin} agentId={agentId} onAccept={() => accept(s)} onDismiss={() => dismiss(s)} />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function ShadowSheet({ call, onClose }: { call: ShadowCall | null; onClose: () => void }) {
  const t = useTranslations("smart.coaching");
  const tc = useTranslations("smart.common");
  const rows = useApi<ShadowRow[]>(call ? `/smart/shadow/calls/${call.call_id}` : null);
  return (
    <Sheet open={!!call} onClose={onClose} title={t("shadowTitle")} description={call ? call.remote_number : undefined} closeLabel={tc("close")}>
      {!rows.data ? (
        <Skeleton className="h-60 rounded-2xl" />
      ) : rows.data.length === 0 ? (
        <p className="text-sm text-subtle">{t("shadowEmpty")}</p>
      ) : (
        <ol className="flex flex-col gap-4">
          {rows.data.map((r) => (
            <li key={r.id} className="flex flex-col gap-2 rounded-2xl border border-border p-3">
              <div className="flex items-center justify-between">
                <span className="text-[11px] text-subtle">#{r.turn_index + 1}</span>
                <Badge tone={r.source === "live" ? "accent" : "neutral"}>{t(`source.${r.source}`)}</Badge>
              </div>
              <div>
                <p className="text-[11px] font-medium text-subtle">{t("customerSaid")}</p>
                <p className="text-sm" dir="auto">
                  {r.customer_text}
                </p>
              </div>
              {r.human_reply && (
                <div className="rounded-xl bg-surface-muted p-2.5">
                  <p className="text-[11px] font-medium text-subtle">{t("humanSaid")}</p>
                  <p className="text-sm" dir="auto">
                    {r.human_reply}
                  </p>
                </div>
              )}
              <div className="rounded-xl bg-accent-soft p-2.5">
                <p className="flex items-center gap-1 text-[11px] font-medium text-accent">
                  <Sparkles className="size-3" aria-hidden /> {t("aiWould")}
                </p>
                <p className="text-sm" dir="auto">
                  {r.suggestion || "—"}
                </p>
              </div>
            </li>
          ))}
        </ol>
      )}
      {call && (
        <div className="mt-4">
          <Link href={`/calls/${call.call_id}`} className="text-sm font-medium text-accent hover:underline">
            {t("openCall")}
          </Link>
        </div>
      )}
    </Sheet>
  );
}

type CallLite = { id: string; remote_number: string; contact_name: string | null; created_at: string; status: string; duration_seconds: number };

function ShadowPanel() {
  const t = useTranslations("smart.coaching");
  const f = useFormat();
  const toast = useToast();
  const errText = useErrorText();
  const isAdmin = useCan("admin");
  const settings = useSmartSettings();
  const list = useApi<ShadowCall[]>("/smart/shadow");
  const calls = useApi<{ items: CallLite[] }>(isAdmin ? "/calls?page_size=30" : null);
  const [open, setOpen] = React.useState<ShadowCall | null>(null);
  const [pick, setPick] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const finished = (calls.data?.items ?? []).filter((c) => c.status === "completed" && c.duration_seconds > 0);

  const review = async () => {
    if (!pick) return;
    setBusy(true);
    try {
      await api(`/smart/shadow/calls/${pick}/review`, { method: "POST" });
      list.reload();
      const c = finished.find((x) => x.id === pick);
      setOpen({ call_id: pick, suggestions: 0, last_at: new Date().toISOString(), remote_number: c?.remote_number ?? "", direction: "" });
      setPick("");
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section
      icon={Eye}
      title={t("shadowTitle")}
      description={t("shadowText")}
      checked={settings.data?.shadow_enabled}
      disabled={!isAdmin || !settings.data}
      onToggle={(v) => settings.patch({ shadow_enabled: v })}
    >
      {isAdmin && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
          <Field label={t("reviewCall")} htmlFor="sh-call" className="flex-1">
            <Select id="sh-call" value={pick} onChange={(e) => setPick(e.target.value)} disabled={!finished.length}>
              <option value="">{finished.length ? t("chooseCall") : t("noFinished")}</option>
              {finished.map((c) => (
                <option key={c.id} value={c.id}>
                  {(c.contact_name || c.remote_number) + " · " + f.dateTime(c.created_at)}
                </option>
              ))}
            </Select>
          </Field>
          <Button variant="secondary" onClick={review} loading={busy} disabled={!pick}>
            <Sparkles aria-hidden /> {t("review")}
          </Button>
        </div>
      )}
      {list.error ? (
        <LoadError onRetry={list.reload} />
      ) : !list.data ? (
        <Skeleton className="h-24 rounded-2xl" />
      ) : list.data.length === 0 ? (
        <p className="rounded-2xl bg-surface-muted px-4 py-6 text-center text-sm text-subtle">{t("shadowEmpty")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border overflow-hidden rounded-2xl border border-border">
          {list.data.map((c) => (
            <li key={c.call_id}>
              <button className="flex w-full items-center gap-3 px-3 py-2.5 text-start hover:bg-surface-muted" onClick={() => setOpen(c)}>
                <span className="min-w-0 flex-1">
                  <Phone value={c.remote_number} />
                  <span className="block text-[11px] text-subtle">{f.ago(c.last_at)}</span>
                </span>
                <Badge tone="accent">{t("suggestionsCount", { count: c.suggestions })}</Badge>
              </button>
            </li>
          ))}
        </ul>
      )}
      <ShadowSheet call={open} onClose={() => setOpen(null)} />
    </Section>
  );
}

export function CoachingTab() {
  const t = useTranslations("smart.coaching");
  const f = useFormat();
  const toast = useToast();
  const errText = useErrorText();
  const isAdmin = useCan("admin");
  const list = useApi<Coaching[]>("/smart/coaching");
  const agents = useApi<AgentLite[]>("/agents");
  const [selected, setSelected] = React.useState<string | null>(null);
  const [pickedAgent, setAgentId] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const agentId = pickedAgent || agents.data?.[0]?.id || "";
  const report = list.data?.find((r) => r.id === selected) ?? list.data?.[0] ?? null;

  const generate = async () => {
    setBusy(true);
    try {
      const r = await api<Coaching>("/smart/coaching", { method: "POST", body: { agent_id: agentId || null } });
      list.setData((rows) => [r, ...(rows ?? [])]);
      setSelected(r.id);
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  const replace = (r: Coaching) => list.setData((rows) => (rows ?? []).map((x) => (x.id === r.id ? r : x)));

  if (list.error) return <LoadError onRetry={list.reload} />;
  return (
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_24rem]">
      <Card className="flex flex-col gap-5 p-5 sm:p-6 animate-slide-up">
        <div className="flex flex-wrap items-start gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
            <GraduationCap className="size-5" aria-hidden />
          </div>
          <div className="min-w-0 flex-1">
            <h3 className="font-semibold tracking-tight">{t("title")}</h3>
            <p className="mt-0.5 text-sm text-muted">{t("description")}</p>
          </div>
          {isAdmin && (
            <Button variant="secondary" size="sm" onClick={generate} loading={busy}>
              <RefreshCw aria-hidden /> {t("generate")}
            </Button>
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          {isAdmin && (
            <Field label={t("forAgent")} htmlFor="co-agent">
              <Select id="co-agent" value={agentId} onChange={(e) => setAgentId(e.target.value)} disabled={!agents.data?.length}>
                {!agents.data?.length && <option value="">—</option>}
                {(agents.data ?? []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} · v{f.number(a.version)}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {list.data && list.data.length > 1 && (
            <Field label={t("reports")} htmlFor="co-report">
              <Select id="co-report" value={report?.id ?? ""} onChange={(e) => setSelected(e.target.value)}>
                {list.data.map((r) => (
                  <option key={r.id} value={r.id}>
                    {t("period", { from: f.date(r.period_start), to: f.date(r.period_end) })}
                  </option>
                ))}
              </Select>
            </Field>
          )}
        </div>
        {!list.data ? (
          <Skeleton className="h-80 rounded-2xl" />
        ) : !report ? (
          <EmptyState icon={GraduationCap} title={t("emptyTitle")} description={t("emptyText")} />
        ) : (
          <Report key={report.id} r={report} agentId={agentId} onChange={replace} />
        )}
      </Card>
      <div className="self-start">
        <ShadowPanel />
      </div>
    </div>
  );
}
