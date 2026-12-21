"use client";
import { CircleDollarSign, HandCoins, KanbanSquare, List, Plus, Search, Trophy, XCircle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { Board, type BoardCol } from "@/components/crm/board";
import { DealSheet } from "@/components/crm/deal-sheet";
import type { Deal, DealList } from "@/components/crm/types";
import { type Stage, stageTone, stageLabel } from "@/components/leads/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Filter = "all" | "open" | "won" | "lost";
const STATUS_TONE = { open: "accent", won: "success", lost: "danger" } as const;

export default function DealsPage() {
  const t = useTranslations("crm.deals");
  const tb = useTranslations("crm.board");
  const locale = useLocale();
  const f = useFormat();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const [view, setView] = React.useState<"list" | "board">("list");
  const [filter, setFilter] = React.useState<Filter>("all");
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [editing, setEditing] = React.useState<Deal | null>(null);
  const [sheet, setSheet] = React.useState(false);
  React.useEffect(() => {
    const id = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(id);
  }, [q]);
  React.useEffect(() => {
    const saved = localStorage.getItem("nida:deals-view");
    // eslint-disable-next-line react-hooks/set-state-in-effect -- restore the last view once
    if (saved === "board" || saved === "list") setView(saved);
  }, []);

  const params = new URLSearchParams();
  if (debounced) params.set("q", debounced);
  if (filter !== "all" && view === "list") params.set("status", filter);
  const { data, loading, error, reload, setData } = useApi<DealList>(`/crm/deals?${params}`);
  const stages = useApi<Stage[]>("/pipeline/stages").data ?? [];
  const stageById = Object.fromEntries(stages.map((s) => [s.id, s]));

  const pick = (v: "list" | "board") => {
    setView(v);
    localStorage.setItem("nida:deals-view", v);
  };
  const open = (d: Deal | null) => (setEditing(d), setSheet(true));

  async function move(dealId: string, to: string) {
    if (!data) return;
    const before = data;
    const stage = stageById[to];
    const status = stage?.is_won ? "won" : stage?.is_lost ? "lost" : "open";
    setData({ ...data, items: data.items.map((d) => (d.id === dealId ? { ...d, stage_id: to || null, status } : d)) });
    try {
      await api(`/crm/deals/${dealId}/move`, { method: "POST", body: { stage_id: to || null } });
      toast(t("moved", { stage: stage ? stageLabel(stage, locale) : tb("noStage") }));
      reload();
    } catch (e) {
      setData(before);
      toast(errorText(e), "error");
    }
  }

  const sum = (items: Deal[]) => items.reduce((acc, d) => acc + Number(d.value_sar ?? 0), 0);
  const columns: BoardCol<Deal>[] = [
    ...stages.map((s) => {
      const items = data?.items.filter((d) => d.stage_id === s.id) ?? [];
      return { id: s.id, title: stageLabel(s, locale), tone: stageTone(s), count: items.length, footer: f.sar(sum(items)), items };
    }),
  ];
  const unstaged = data?.items.filter((d) => !d.stage_id || !stageById[d.stage_id]) ?? [];
  if (unstaged.length) columns.push({ id: "", title: tb("noStage"), tone: "neutral", count: unstaged.length, footer: f.sar(sum(unstaged)), items: unstaged });

  const totals = data?.totals;
  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={
          <>
            <div className="material inline-flex rounded-xl p-1" role="group" aria-label={tb("view")}>
              {(["list", "board"] as const).map((v) => {
                const Icon = v === "list" ? List : KanbanSquare;
                return (
                  <button
                    key={v}
                    onClick={() => pick(v)}
                    aria-pressed={view === v}
                    className={cn("flex h-8 items-center gap-1.5 rounded-lg px-3 text-sm transition", view === v ? "bg-surface-solid font-medium shadow-sm" : "text-muted hover:text-fg")}
                  >
                    <Icon className="size-4" /> {tb(v)}
                  </button>
                );
              })}
            </div>
            {canEdit && (
              <Button onClick={() => open(null)}>
                <Plus /> {t("add")}
              </Button>
            )}
          </>
        }
      />

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { icon: HandCoins, label: t("openValue"), value: totals ? f.sar(totals.open_value) : null, sub: totals ? t("nDeals", { n: f.number(totals.open_count), count: totals.open_count }) : "" },
          { icon: Trophy, label: t("wonValue"), value: totals ? f.sar(totals.won_value) : null, sub: totals ? t("nDeals", { n: f.number(totals.won_count), count: totals.won_count }) : "", tone: "text-success" },
          { icon: XCircle, label: t("lost"), value: totals ? f.number(totals.lost_count) : null, sub: t("lostHint"), tone: "text-danger" },
          {
            icon: CircleDollarSign,
            label: t("winRate"),
            value: totals ? (totals.won_count + totals.lost_count ? f.percent(totals.won_count / (totals.won_count + totals.lost_count)) : "—") : null,
            sub: t("winRateHint"),
          },
        ].map((k) => (
          <Card key={k.label} className="flex flex-col gap-1 p-4">
            <span className="flex items-center gap-2 text-xs text-muted">
              <k.icon className={cn("size-4", k.tone ?? "text-accent")} /> {k.label}
            </span>
            {k.value === null ? <Skeleton className="h-7 w-24" /> : <span className="text-xl font-semibold tabular">{k.value}</span>}
            <span className="text-xs text-subtle">{k.sub}</span>
          </Card>
        ))}
      </div>

      <Card className="mb-4 flex flex-col gap-3 p-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-subtle" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
        </div>
        {view === "list" && (
          <Tabs<Filter>
            label={t("status")}
            value={filter}
            onChange={setFilter}
            items={(["all", "open", "won", "lost"] as const).map((v) => ({ value: v, label: t(`filters.${v}`) }))}
          />
        )}
      </Card>

      {error && !data ? (
        <Card>
          <EmptyState icon={HandCoins} title={t("errorTitle")} description={errorText(error)} action={<Button onClick={reload}>{tb("retry")}</Button>} />
        </Card>
      ) : loading && !data ? (
        <Card className="divide-y divide-[var(--border)]">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="flex items-center gap-4 px-5 py-4">
              <Skeleton className="h-4 w-48" />
              <Skeleton className="ms-auto h-4 w-20" />
            </div>
          ))}
        </Card>
      ) : !data?.items.length && view === "list" ? (
        <Card>
          {debounced || filter !== "all" ? (
            <EmptyState icon={Search} title={t("noMatchTitle")} description={t("noMatchBody")} />
          ) : (
            <EmptyState
              icon={HandCoins}
              title={t("emptyTitle")}
              description={t("emptyBody")}
              action={
                canEdit && (
                  <Button onClick={() => open(null)}>
                    <Plus /> {t("add")}
                  </Button>
                )
              }
            />
          )}
        </Card>
      ) : view === "board" ? (
        <Board
          label={t("title")}
          columns={columns}
          canMove={canEdit}
          onMove={move}
          emptyColumn={tb("emptyColumn")}
          renderCard={(d) => (
            <button className="flex w-full flex-col gap-1.5 pe-5 text-start" onClick={() => canEdit && open(d)} draggable={false}>
              <span className="truncate text-sm font-medium">{d.title}</span>
              {(d.contact_name || d.company_name) && <span className="truncate text-xs text-muted">{[d.contact_name, d.company_name].filter(Boolean).join(" · ")}</span>}
              <span className="flex items-center justify-between">
                <span className="text-sm font-semibold tabular">{f.sar(d.value_sar)}</span>
                <Badge tone={STATUS_TONE[d.status]} icon={statusIcon(d.status)}>{t(`statuses.${d.status}`)}</Badge>
              </span>
            </button>
          )}
        />
      ) : (
        <Card className={cn("overflow-hidden transition-opacity", loading && "opacity-60")}>
          <table className="hidden w-full text-sm md:table">
            <thead>
              <tr className="border-b border-border text-xs text-subtle">
                <th className="px-5 py-3 text-start font-medium">{t("dealTitle")}</th>
                <th className="px-3 py-3 text-start font-medium">{t("contact")}</th>
                <th className="px-3 py-3 text-start font-medium">{t("stage")}</th>
                <th className="px-3 py-3 text-start font-medium">{t("status")}</th>
                <th className="px-3 py-3 text-end font-medium">{t("value")}</th>
                <th className="px-5 py-3 text-end font-medium">{t("updated")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {data!.items.map((d) => (
                <tr key={d.id} onClick={() => canEdit && open(d)} className={cn("transition hover:bg-surface-muted", canEdit && "cursor-pointer")}>
                  <td className="px-5 py-3 font-medium">{d.title}</td>
                  <td className="px-3 py-3">
                    {d.contact_id ? (
                      <Link href={`/leads/${d.contact_id}`} className="hover:underline" onClick={(e) => e.stopPropagation()}>
                        {d.contact_name}
                      </Link>
                    ) : (
                      <span className="text-subtle">—</span>
                    )}
                    {d.company_name && <span className="block text-xs text-subtle">{d.company_name}</span>}
                  </td>
                  <td className="px-3 py-3 text-muted">{d.stage_id ? (stageLabel(stageById[d.stage_id], locale) || "—") : "—"}</td>
                  <td className="px-3 py-3">
                    <Badge tone={STATUS_TONE[d.status]} icon={statusIcon(d.status)}>{t(`statuses.${d.status}`)}</Badge>
                  </td>
                  <td className="px-3 py-3 text-end font-medium tabular">{f.sar(d.value_sar)}</td>
                  <td className="px-5 py-3 text-end text-muted">{f.ago(d.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="divide-y divide-[var(--border)] md:hidden">
            {data!.items.map((d) => (
              <li key={d.id}>
                <button className="flex w-full items-center gap-3 px-4 py-3 text-start" onClick={() => canEdit && open(d)}>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{d.title}</p>
                    <p className="truncate text-xs text-muted">{[d.contact_name, d.stage_id ? stageLabel(stageById[d.stage_id], locale) : null].filter(Boolean).join(" · ") || "—"}</p>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <span className="text-sm font-semibold tabular">{f.sar(d.value_sar)}</span>
                    <Badge tone={STATUS_TONE[d.status]} icon={statusIcon(d.status)}>{t(`statuses.${d.status}`)}</Badge>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <DealSheet open={sheet} onClose={() => setSheet(false)} deal={editing} stages={stages} onSaved={reload} />
    </>
  );
}
