"use client";
import { KanbanSquare, List, Search, Settings2, ShieldCheck, Upload } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { Board, type BoardCol } from "@/components/crm/board";
import { StageManager } from "@/components/crm/stage-manager";
import type { BoardData } from "@/components/crm/types";
import { type ContactRow, stageTone, stageLabel } from "@/components/leads/types";
import { useCan } from "@/components/shell/me-context";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

export default function PipelinePage() {
  const t = useTranslations("crm.pipeline");
  const tb = useTranslations("crm.board");
  const locale = useLocale();
  const f = useFormat();
  const canEdit = useCan("agent");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [managing, setManaging] = React.useState(false);
  React.useEffect(() => {
    const id = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(id);
  }, [q]);
  const { data, loading, error, reload, setData } = useApi<BoardData>(`/crm/board?${new URLSearchParams({ q: debounced })}`);

  async function move(contactId: string, to: string) {
    if (!data) return;
    const before = data;
    // Optimistic: move the card now, roll back if the API says no.
    const card = data.columns.flatMap((c) => c.items).find((i) => i.id === contactId);
    if (!card) return;
    setData({
      ...data,
      columns: data.columns.map((c) => {
        const id = c.stage?.id ?? "";
        if (c.items.some((i) => i.id === contactId))
          return { ...c, count: c.count - 1, items: c.items.filter((i) => i.id !== contactId) };
        if (id === to) return { ...c, count: c.count + 1, items: [{ ...card, stage_id: to || null }, ...c.items] };
        return c;
      }),
    });
    try {
      await api(`/crm/contacts/${contactId}/move`, { method: "POST", body: { stage_id: to || null } });
      const stage = data.columns.find((c) => (c.stage?.id ?? "") === to)?.stage;
      toast(t("moved", { stage: stage ? stageLabel(stage, locale) : tb("noStage") }));
    } catch (e) {
      setData(before);
      toast(errorText(e), "error");
    }
  }

  const columns: BoardCol<ContactRow>[] =
    data?.columns.map((c) => ({
      id: c.stage?.id ?? "",
      title: c.stage ? stageLabel(c.stage, locale) : tb("noStage"),
      tone: stageTone(c.stage ?? undefined),
      count: c.count,
      footer: c.count > c.items.length ? tb("showing", { shown: f.number(c.items.length), total: f.number(c.count) }) : undefined,
      items: c.items,
    })) ?? [];

  return (
    <>
      <PageHeader
        title={t("title")}
        description={data ? t("count", { n: f.number(data.total), count: data.total }) : t("subtitle")}
        actions={
          <>
            <div className="inline-flex gap-0.5 rounded-[10px] bg-surface-muted p-[3px] ring-1 ring-inset ring-border" role="group" aria-label={tb("view")}>
              <Link href="/leads" className="flex size-8 items-center justify-center rounded-lg text-muted hover:text-fg" aria-label={tb("list")} data-tip={tb("list")}>
                <List className="size-4" />
              </Link>
              <span className="flex size-8 items-center justify-center rounded-lg bg-surface-solid text-fg shadow-[0_1px_2px_rgb(16_24_40/0.08)] ring-1 ring-border" aria-current="page" aria-label={tb("board")} data-tip={tb("board")}>
                <KanbanSquare className="size-4" />
              </span>
            </div>
            {canAdmin && (
              <Button variant="secondary" size="icon" aria-label={t("stages")} onClick={() => setManaging(true)}>
                <Settings2 />
              </Button>
            )}
          </>
        }
      />

      <div className="relative mb-4 sm:max-w-md">
        <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-subtle" aria-hidden />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
      </div>

      {error && !data ? (
        <Card>
          <EmptyState icon={KanbanSquare} title={t("errorTitle")} description={errorText(error)} action={<Button onClick={reload}>{tb("retry")}</Button>} />
        </Card>
      ) : loading && !data ? (
        <div className="flex gap-3 overflow-hidden">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="material flex w-[288px] shrink-0 flex-col gap-2 rounded-3xl p-3">
              <Skeleton className="h-5 w-28" />
              {Array.from({ length: 3 }).map((__, j) => (
                <Skeleton key={j} className="h-20 rounded-2xl" />
              ))}
            </div>
          ))}
        </div>
      ) : data && data.total === 0 && !debounced ? (
        <Card>
          <EmptyState
            icon={KanbanSquare}
            title={t("emptyTitle")}
            description={t("emptyBody")}
            action={
              canEdit && (
                <Link href="/import" className={buttonVariants()}>
                  <Upload /> {t("import")}
                </Link>
              )
            }
          />
        </Card>
      ) : (
        <div className={loading ? "opacity-70 transition-opacity" : "transition-opacity"}>
          <Board
            label={t("title")}
            columns={columns}
            canMove={canEdit}
            onMove={move}
            emptyColumn={debounced ? t("noMatch") : tb("emptyColumn")}
            renderCard={(c) => (
              <Link href={`/leads/${c.id}`} className="flex flex-col gap-1.5 pe-5 outline-none" draggable={false}>
                <span className="flex items-center gap-1.5 text-sm font-medium">
                  <span className="truncate">{c.full_name || t("noName")}</span>
                  {c.has_consent && <ShieldCheck className="size-3.5 shrink-0 text-success" aria-label={t("consent")} />}
                </span>
                {c.company_name && <span className="truncate text-xs text-muted">{c.company_name}</span>}
                <span className="text-xs text-subtle">
                  <Phone value={c.phone ?? c.email} />
                </span>
                <span className="flex items-center justify-between text-[11px] text-subtle">
                  <span>{c.last_contacted_at ? t("lastContact", { when: f.ago(c.last_contacted_at) }) : t("neverContacted")}</span>
                  {c.score > 0 && (
                    <span className="rounded-full bg-accent-soft px-1.5 py-0.5 font-medium text-accent tabular" title={t("score")}>
                      {f.number(c.score)}
                    </span>
                  )}
                </span>
              </Link>
            )}
          />
        </div>
      )}

      <StageManager open={managing} onClose={() => setManaging(false)} onChanged={reload} />
    </>
  );
}
