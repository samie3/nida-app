"use client";
import { useDuration } from "@/components/calls/shared";
import { BarChart3, CalendarCheck, Coins, Download, FileSpreadsheet, PhoneCall, PhoneIncoming, Timer } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { ReportSheetExport } from "@/components/google/report-sheet-export";
import { ChannelIcon } from "@/components/phase3/shared";
import { CHANNELS } from "@/components/phase3/types";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { buttonVariants } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Row = { id: string; name: string; calls: number; answered: number; connect_rate: number; meetings: number; talk_seconds: number };
type Overview = {
  range: { start: string; end: string; timezone: string };
  totals: {
    calls: number;
    answered: number;
    connect_rate: number;
    outbound: number;
    inbound: number;
    talk_seconds: number;
    avg_talk_seconds: number;
    meetings: number;
    meetings_by_ai: number;
    meeting_rate: number;
    new_contacts: number;
    cost_usd: number;
    cost_sar: number;
    cost_per_meeting_sar: number | null;
  };
  outcomes: Record<string, number>;
  days: { date: string; calls: number; answered: number; meetings: number }[];
  by_campaign: Row[];
  by_agent: Row[];
  by_line: Row[];
  messages: Record<string, { sent: number; failed: number; blocked: number; received: number; delivered: number; read: number }>;
  costs: { provider: string; cost_usd: number; cost_sar: number; requests: number }[];
};
type Filters = { campaigns: { id: string; name: string }[]; agents: { id: string; name: string }[]; lines: { id: string; name: string }[] };

const OUTCOME_ORDER = ["meeting", "interested", "callback", "not_interested", "voicemail", "wrong_number", "opt_out", "other"];
const OUTCOME_COLOR: Record<string, string> = {
  meeting: "bg-success",
  interested: "bg-accent",
  callback: "bg-warning",
  not_interested: "bg-border-strong",
  opt_out: "bg-danger",
};

function ymd(d: Date) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Riyadh" }).format(d);
}

function Kpi({ icon: Icon, label, value, hint }: { icon: typeof PhoneCall; label: string; value: string; hint?: string }) {
  return (
    <Card className="flex flex-col gap-2 p-4 animate-fade-in">
      <div className="flex items-center gap-2 text-xs text-muted">
        <span className="flex size-7 items-center justify-center rounded-lg bg-accent-soft text-accent">
          <Icon className="size-3.5" />
        </span>
        {label}
      </div>
      <p className="text-2xl font-semibold tracking-tight tabular">{value}</p>
      {hint && <p className="text-xs text-subtle">{hint}</p>}
    </Card>
  );
}

function DayChart({ days }: { days: Overview["days"] }) {
  const t = useTranslations("reports");
  const f = useFormat();
  const locale = useLocale();
  const max = Math.max(1, ...days.map((d) => d.calls));
  const label = new Intl.DateTimeFormat(locale === "ar" ? "ar-SA" : "en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  const every = Math.ceil(days.length / 10);
  return (
    <div>
      <div className="flex h-48 items-end gap-[3px]" role="img" aria-label={t("perDay")}>
        {days.map((d) => (
          <div
            key={d.date}
            className="group relative flex h-full flex-1 flex-col justify-end"
            title={`${label.format(new Date(d.date))}: ${f.number(d.calls)} · ${f.number(d.answered)} · ${f.number(d.meetings)}`}
          >
            <div className="relative w-full overflow-hidden rounded-t-md bg-accent/20 transition-all group-hover:bg-accent/30" style={{ height: `${(d.calls / max) * 100}%`, minHeight: d.calls ? 3 : 0 }}>
              <div className="absolute inset-x-0 bottom-0 rounded-t-md bg-accent" style={{ height: d.calls ? `${(d.answered / d.calls) * 100}%` : 0 }} />
            </div>
            {d.meetings > 0 && <span className="absolute -top-1 start-1/2 size-1.5 -translate-x-1/2 rounded-full bg-success rtl:translate-x-1/2" />}
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-[3px] text-[10px] text-subtle">
        {days.map((d, i) => (
          <span key={d.date} className="flex-1 truncate text-center">
            {i % every === 0 ? label.format(new Date(d.date)) : ""}
          </span>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap gap-4 text-xs text-muted">
        <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-accent/25" /> {t("calls")}</span>
        <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-accent" /> {t("answered")}</span>
        <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-full bg-success" /> {t("meetings")}</span>
      </div>
    </div>
  );
}

function BreakdownTable({ rows, empty }: { rows: Row[]; empty: string }) {
  const t = useTranslations("reports");
  const f = useFormat();
  if (!rows.length) return <p className="p-5 text-sm text-subtle">{empty}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-subtle">
            <th className="px-5 py-2.5 text-start font-medium">{t("name")}</th>
            <th className="px-3 py-2.5 text-end font-medium">{t("calls")}</th>
            <th className="px-3 py-2.5 text-end font-medium">{t("connectRate")}</th>
            <th className="px-3 py-2.5 text-end font-medium">{t("meetings")}</th>
            <th className="px-5 py-2.5 text-end font-medium">{t("talkTime")}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[var(--border)]">
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="px-5 py-2.5 font-medium">{r.name || "—"}</td>
              <td className="px-3 py-2.5 text-end tabular">{f.number(r.calls)}</td>
              <td className="px-3 py-2.5 text-end">
                <div className="flex items-center justify-end gap-2">
                  <div className="hidden h-1.5 w-16 overflow-hidden rounded-full bg-surface-muted sm:block">
                    <div className="h-full rounded-full bg-accent" style={{ width: `${r.connect_rate * 100}%` }} />
                  </div>
                  <span className="tabular">{f.percent(r.connect_rate)}</span>
                </div>
              </td>
              <td className="px-3 py-2.5 text-end tabular">{f.number(r.meetings)}</td>
              <td className="px-5 py-2.5 text-end tabular">{f.number(Math.round(r.talk_seconds / 60))} {t("min")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function ReportsPage() {
  const t = useTranslations("reports");
  const tfix = useTranslations("fix");
  const tcs = useTranslations("calls");
  const f = useFormat();
  const [preset, setPreset] = React.useState("30");
  // "Now" is read once when the page opens (render must stay pure).
  const [now] = React.useState(() => Date.now());
  const [from, setFrom] = React.useState(() => ymd(new Date(now - 29 * 86_400_000)));
  const [to, setTo] = React.useState(() => ymd(new Date(now)));
  const [campaign, setCampaign] = React.useState("");
  const [agent, setAgent] = React.useState("");
  const [line, setLine] = React.useState("");
  const [tab, setTab] = React.useState<"campaign" | "agent" | "line">("campaign");
  const { data: filters } = useApi<Filters>("/reports/filters");
  const range = React.useMemo(() => {
    if (preset === "custom") return { start: from, end: to };
    const days = Number(preset);
    return { start: ymd(new Date(now - (days - 1) * 86_400_000)), end: ymd(new Date(now)) };
  }, [preset, from, to, now]);
  const params = new URLSearchParams(range);
  if (campaign) params.set("campaign_id", campaign);
  if (agent) params.set("agent_id", agent);
  if (line) params.set("line_id", line);
  const { data, loading, error } = useApi<Overview>(`/reports/overview?${params}`);
  const exportUrl = (format: string, kind: string) => `/api/reports/export?${new URLSearchParams({ ...Object.fromEntries(params), format, kind })}`;
  const tot = data?.totals;
  const outcomeTotal = data ? Object.values(data.outcomes).reduce((a, b) => a + b, 0) : 0;
  const mins = useDuration();

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={
          <>
            <a href={exportUrl("csv", "calls")} className={buttonVariants({ variant: "secondary", size: "icon" })} download aria-label={t("exportCsv")} data-tip={t("exportCsv")}>
              <Download />
            </a>
            <a href={exportUrl("xlsx", "calls")} className={buttonVariants({ variant: "secondary", size: "icon" })} download aria-label={t("exportExcel")} data-tip={t("exportExcel")}>
              <FileSpreadsheet />
            </a>
            <ReportSheetExport
              filters={{
                ...range,
                ...(campaign ? { campaign_id: campaign } : {}),
                ...(agent ? { agent_id: agent } : {}),
                ...(line ? { line_id: line } : {}),
              }}
            />
          </>
        }
      />
      <Card className="mb-5 flex flex-wrap items-end gap-2 p-3">
        <Select aria-label={t("period")} value={preset} onChange={(e) => setPreset(e.target.value)} className="w-auto">
          {["7", "30", "90", "custom"].map((p) => (
            <option key={p} value={p}>
              {t(`preset.${p}`)}
            </option>
          ))}
        </Select>
        {preset === "custom" && (
          <>
            <Input type="date" aria-label={t("from")} value={from} max={to} onChange={(e) => setFrom(e.target.value)} className="w-auto" />
            <Input type="date" aria-label={t("to")} value={to} min={from} onChange={(e) => setTo(e.target.value)} className="w-auto" />
          </>
        )}
        <Select aria-label={t("allCampaigns")} value={campaign} onChange={(e) => setCampaign(e.target.value)} className="w-auto max-w-[12rem]">
          <option value="">{t("allCampaigns")}</option>
          {filters?.campaigns.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        <Select aria-label={t("allAgents")} value={agent} onChange={(e) => setAgent(e.target.value)} className="w-auto max-w-[12rem]">
          <option value="">{t("allAgents")}</option>
          {filters?.agents.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        <Select aria-label={t("allLines")} value={line} onChange={(e) => setLine(e.target.value)} className="w-auto max-w-[12rem]">
          <option value="">{t("allLines")}</option>
          {filters?.lines.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
      </Card>

      {error && !data ? (
        <Card className="p-6 text-sm text-danger">{t("loadError")}</Card>
      ) : !data || !tot ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-28 rounded-3xl" />)}
        </div>
      ) : (
        <div className={cn("flex flex-col gap-5 transition-opacity", loading && "opacity-60")}>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
            <Kpi icon={PhoneCall} label={t("calls")} value={f.number(tot.calls)} hint={t("inOut", { out: f.number(tot.outbound), in: f.number(tot.inbound) })} />
            <Kpi icon={PhoneIncoming} label={t("connectRate")} value={f.percent(tot.connect_rate)} hint={t("answeredN", { n: f.number(tot.answered) })} />
            <Kpi icon={CalendarCheck} label={t("meetings")} value={f.number(tot.meetings)} hint={t("byAiN", { n: f.number(tot.meetings_by_ai) })} />
            <Kpi icon={Timer} label={t("avgTalk")} value={mins(tot.avg_talk_seconds)} hint={t("totalMin", { n: f.number(Math.round(tot.talk_seconds / 60)) })} />
            <Kpi icon={Coins} label={t("cost")} value={f.sar(tot.cost_sar)} hint={`$${tot.cost_usd.toFixed(2)}`} />
            <Kpi icon={BarChart3} label={t("costPerMeeting")} value={tot.cost_per_meeting_sar === null ? "—" : f.sar(tot.cost_per_meeting_sar)} hint={t("newLeads", { n: f.number(tot.new_contacts) })} />
          </div>

          {tot.calls === 0 && tot.meetings === 0 ? (
            <Card>
              <EmptyState
                icon={BarChart3}
                title={t("emptyTitle")}
                description={t("emptyBody")}
                action={
                  <Link href="/campaigns/new" className={buttonVariants({ size: "sm" })}>
                    {tfix("newCampaign")}
                  </Link>
                }
              />
            </Card>
          ) : (
            <div className="grid gap-5 lg:grid-cols-3">
              <Card className="lg:col-span-2">
                <CardHeader>
                  <CardTitle>{t("perDay")}</CardTitle>
                </CardHeader>
                <CardContent>
                  <DayChart days={data.days} />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>{t("outcomes")}</CardTitle>
                </CardHeader>
                <CardContent className="flex flex-col gap-3">
                  {outcomeTotal === 0 && <p className="text-sm text-subtle">{t("noOutcomes")}</p>}
                  {OUTCOME_ORDER.filter((o) => data.outcomes[o]).map((o) => (
                    <div key={o} className="flex flex-col gap-1">
                      <div className="flex justify-between text-sm">
                        <span>{tcs.has(`outcome.${o}`) ? tcs(`outcome.${o}`) : o}</span>
                        <span className="tabular text-muted">{f.number(data.outcomes[o])}</span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-surface-muted">
                        <div className={cn("h-full rounded-full", OUTCOME_COLOR[o] ?? "bg-accent/60")} style={{ width: `${(data.outcomes[o] / outcomeTotal) * 100}%` }} />
                      </div>
                    </div>
                  ))}
                </CardContent>
              </Card>
            </div>
          )}

          <Card>
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-3 sm:px-5">
              <Tabs
                label={t("breakdown")}
                value={tab}
                onChange={setTab}
                items={[
                  { value: "campaign", label: t("byCampaign") },
                  { value: "agent", label: t("byAgent") },
                  { value: "line", label: t("byLine") },
                ]}
              />
              <a href={exportUrl("xlsx", "summary")} className={buttonVariants({ variant: "ghost", size: "sm" })} download>
                <FileSpreadsheet /> {t("exportSummary")}
              </a>
            </div>
            <BreakdownTable rows={tab === "campaign" ? data.by_campaign : tab === "agent" ? data.by_agent : data.by_line} empty={t("noRows")} />
          </Card>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>{t("messages")}</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-3 gap-3">
                {CHANNELS.map((ch) => {
                  const m = data.messages[ch] ?? { sent: 0, received: 0, failed: 0, blocked: 0, delivered: 0, read: 0 };
                  return (
                    <div key={ch} className="flex flex-col gap-1 rounded-2xl bg-surface-muted p-3">
                      <span className="flex items-center gap-1.5 text-xs text-muted">
                        <ChannelIcon channel={ch} className="size-3.5" /> {t(`channel.${ch}`)}
                      </span>
                      <span className="text-xl font-semibold tabular">{f.number(m.sent)}</span>
                      <span className="text-[11px] text-subtle">
                        {t("received", { n: f.number(m.received) })}
                        {m.failed + m.blocked > 0 && ` · ${t("notSent", { n: f.number(m.failed + m.blocked) })}`}
                      </span>
                    </div>
                  );
                })}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>{t("costByProvider")}</CardTitle>
              </CardHeader>
              <CardContent>
                {data.costs.length === 0 ? (
                  <p className="text-sm text-subtle">{t("noCosts")}</p>
                ) : (
                  <ul className="flex flex-col divide-y divide-[var(--border)]">
                    {data.costs.map((c) => (
                      <li key={c.provider} className="flex items-center justify-between gap-3 py-2 text-sm">
                        <span className="font-medium">{c.provider}</span>
                        <span className="text-xs text-subtle">{t("requests", { n: f.number(c.requests) })}</span>
                        <span className="ms-auto tabular">{f.sar(c.cost_sar)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
