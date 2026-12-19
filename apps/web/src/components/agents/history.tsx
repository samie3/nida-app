"use client";
import { FileText, History, RotateCcw } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import type { Agent, AgentVersion } from "./types";

export function HistorySection({ agent, onRestored }: { agent: Agent; onRestored: (a: Agent) => void }) {
  const t = useTranslations("agents");
  const tc = useTranslations("common");
  const f = useFormat();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, reload } = useApi<AgentVersion[]>(`/agents/${agent.id}/versions?v=${agent.version}`);
  const [prompt, setPrompt] = React.useState<{ system_prompt: string; greeting: string; closing: string } | null>(null);
  const [loadingPrompt, setLoadingPrompt] = React.useState(false);

  async function restore(v: number) {
    try {
      const a = await api<Agent>(`/agents/${agent.id}/versions/${v}/restore`, { method: "POST" });
      toast(t("restored", { n: f.number(v) }));
      onRestored(a);
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function showPrompt() {
    setLoadingPrompt(true);
    try {
      setPrompt(await api(`/agents/${agent.id}/prompt`));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setLoadingPrompt(false);
    }
  }

  const note = (n: string) => {
    if (n === "created") return t("history.created");
    const m = /^restored:v(\d+)$/.exec(n);
    if (m) return t("history.restoredFrom", { n: f.number(Number(m[1])) });
    return n;
  };

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <CardTitle>{t("history.title")}</CardTitle>
          <CardDescription>{t("history.subtitle")}</CardDescription>
        </div>
        <Button variant="secondary" size="sm" onClick={showPrompt} loading={loadingPrompt}>
          <FileText /> {t("history.viewPrompt")}
        </Button>
      </CardHeader>
      <div className="px-5 pb-5 sm:px-6">
        {!data ? (
          <SkeletonRows rows={4} />
        ) : data.length === 0 ? (
          <EmptyState icon={History} title={t("history.empty")} />
        ) : (
          <ol className="relative flex flex-col gap-1 border-s border-border ps-5">
            {data.map((v) => (
              <li key={v.version} className="relative rounded-2xl p-3 transition hover:bg-surface-muted/60">
                <span className={cn("absolute -start-[27px] top-4 size-3 rounded-full border-2 border-[var(--surface-solid)]", v.current ? "bg-accent" : "bg-border-strong")} />
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold tabular">{t("versionN", { n: f.number(v.version) })}</span>
                  {v.current && <Badge tone="accent">{t("history.current")}</Badge>}
                  {v.note && <span className="text-sm text-muted">{note(v.note)}</span>}
                  <span className="ms-auto text-xs text-subtle">{f.dateTime(v.created_at)}</span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-1">
                  {v.created_by && <span className="me-1 text-xs text-subtle">{v.created_by}</span>}
                  {v.changes.slice(0, 8).map((c) => (
                    <Badge key={c} className="text-[11px]">
                      {t.has(`fields.${c}`) ? t(`fields.${c}`) : c}
                    </Badge>
                  ))}
                  {v.changes.length > 8 && <Badge className="text-[11px]">+{f.number(v.changes.length - 8)}</Badge>}
                  {!v.current && canAdmin && (
                    <ConfirmButton size="sm" variant="ghost" className="ms-auto" onConfirm={() => restore(v.version)}>
                      <RotateCcw /> {t("history.restore")}
                    </ConfirmButton>
                  )}
                </div>
              </li>
            ))}
          </ol>
        )}
      </div>
      <Sheet open={!!prompt} onClose={() => setPrompt(null)} title={t("history.promptTitle")} description={t("history.promptHint")} closeLabel={tc("close")}>
        {prompt && (
          <div className="flex flex-col gap-4">
            <div>
              <p className="mb-1 text-xs font-medium text-subtle">{t("fields.greeting")}</p>
              <p dir="auto" className="rounded-2xl bg-surface-muted p-3 text-sm">
                {prompt.greeting}
              </p>
            </div>
            <div>
              <p className="mb-1 text-xs font-medium text-subtle">{t("history.systemPrompt")}</p>
              <pre dir="auto" className="max-h-[60dvh] overflow-auto whitespace-pre-wrap rounded-2xl bg-surface-muted p-3 font-sans text-xs leading-relaxed">
                {prompt.system_prompt}
              </pre>
            </div>
          </div>
        )}
      </Sheet>
    </Card>
  );
}
