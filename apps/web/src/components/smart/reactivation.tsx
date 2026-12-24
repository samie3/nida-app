"use client";
import { Pencil, Play, Plus, Power, PowerOff, RefreshCw, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { fieldsOk } from "@/lib/validity";
import { LoadError } from "./shared";
import type { AgentLite, Rule } from "./types";

type Named = { id: string; name: string };
type Draft = Omit<Rule, "id" | "campaign_id" | "campaign_status" | "last_run_at" | "last_stats" | "eligible_now"> & { id?: string };
const EMPTY: Draft = { name: "", enabled: true, every_days: 90, stage_ids: [], tag_ids: [], agent_id: null, purpose: "promo", reason: "", max_per_run: 200 };

function Chips({ items, value, onChange, anyLabel }: { items: Named[]; value: string[]; onChange: (v: string[]) => void; anyLabel: string }) {
  return (
    <div className="flex flex-wrap gap-2">
      <button
        type="button"
        aria-pressed={value.length === 0}
        onClick={() => onChange([])}
        className={cn("rounded-full border px-3 py-1 text-xs", value.length === 0 ? "border-accent bg-accent-soft text-accent" : "border-border-strong text-muted")}
      >
        {anyLabel}
      </button>
      {items.map((it) => {
        const on = value.includes(it.id);
        return (
          <button
            key={it.id}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((x) => x !== it.id) : [...value, it.id])}
            className={cn("rounded-full border px-3 py-1 text-xs", on ? "border-accent bg-accent-soft text-accent" : "border-border-strong text-muted hover:text-fg")}
          >
            {it.name}
          </button>
        );
      })}
    </div>
  );
}

function RuleSheet({ draft, onClose, onSaved }: { draft: Draft | null; onClose: () => void; onSaved: () => void }) {
  const t = useTranslations("smart.reactivation");
  const tc = useTranslations("smart.common");
  const toast = useToast();
  const errText = useErrorText();
  const open = draft !== null;
  const stages = useApi<Named[]>(open ? "/pipeline/stages" : null);
  const tags = useApi<Named[]>(open ? "/tags" : null);
  const agents = useApi<AgentLite[]>(open ? "/agents" : null);
  const [d, setD] = React.useState<Draft>(EMPTY);
  const [busy, setBusy] = React.useState(false);
  // Load the draft each time the sheet opens with a new one (state adjusted during render, no effect).
  const [prevDraft, setPrevDraft] = React.useState<Draft | null>(null);
  if (draft !== prevDraft) {
    setPrevDraft(draft);
    if (draft) setD(draft);
  }
  const boxRef = React.useRef<HTMLDivElement>(null);
  const save = async () => {
    if (!fieldsOk(boxRef.current)) return;
    setBusy(true);
    try {
      const { id, ...body } = { ...d, name: d.name.trim(), reason: d.reason.trim() };
      await api(id ? `/smart/reactivation/${id}` : "/smart/reactivation", { method: id ? "PATCH" : "POST", body });
      toast(tc("saved"));
      onSaved();
      onClose();
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={d.id ? d.name : t("new")}
      description={t("description")}
      closeLabel={tc("close")}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            {tc("cancel")}
          </Button>
          <Button onClick={save} loading={busy} disabled={!d.name.trim()}>
            {tc("save")}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4" ref={boxRef}>
        <Field label={t("name")} htmlFor="ra-name">
          <Input id="ra-name" required maxLength={200} value={d.name} placeholder={t("namePlaceholder")} onChange={(e) => setD({ ...d, name: e.target.value })} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("every")} htmlFor="ra-every">
            <Input id="ra-every" type="number" required min={7} max={730} step={1} value={Number.isNaN(d.every_days) ? "" : d.every_days} onChange={(e) => setD({ ...d, every_days: e.target.value === "" ? Number.NaN : Number(e.target.value) })} />
          </Field>
          <Field label={t("maxPerRun")} htmlFor="ra-max">
            <Input id="ra-max" type="number" required min={1} max={5000} step={1} value={Number.isNaN(d.max_per_run) ? "" : d.max_per_run} onChange={(e) => setD({ ...d, max_per_run: e.target.value === "" ? Number.NaN : Number(e.target.value) })} />
          </Field>
        </div>
        <Field label={t("stages")}>
          <Chips items={stages.data ?? []} value={d.stage_ids} onChange={(v) => setD({ ...d, stage_ids: v })} anyLabel={t("any")} />
        </Field>
        <Field label={t("tags")}>
          <Chips items={tags.data ?? []} value={d.tag_ids} onChange={(v) => setD({ ...d, tag_ids: v })} anyLabel={t("any")} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("agent")} htmlFor="ra-agent">
            <Select id="ra-agent" value={d.agent_id ?? ""} onChange={(e) => setD({ ...d, agent_id: e.target.value || null })}>
              <option value="">{t("noAgent")}</option>
              {(agents.data ?? []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("purpose")} htmlFor="ra-purpose">
            <Select id="ra-purpose" value={d.purpose} onChange={(e) => setD({ ...d, purpose: e.target.value as Draft["purpose"] })}>
              {(["promo", "service", "reminder"] as const).map((p) => (
                <option key={p} value={p}>
                  {t(`purposes.${p}`)}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Field label={t("reason")} htmlFor="ra-reason">
          <Input id="ra-reason" value={d.reason} placeholder={t("reasonPlaceholder")} onChange={(e) => setD({ ...d, reason: e.target.value })} />
        </Field>
        <div className="flex items-center justify-between">
          <span className="text-sm font-medium">{t("enabled")}</span>
          <Switch checked={d.enabled} onChange={(v) => setD({ ...d, enabled: v })} label={t("enabled")} />
        </div>
      </div>
    </Sheet>
  );
}

export function ReactivationTab() {
  const t = useTranslations("smart.reactivation");
  const tc = useTranslations("smart.common");
  const f = useFormat();
  const toast = useToast();
  const errText = useErrorText();
  const canEdit = useCan("admin");
  const { data, error, reload } = useApi<Rule[]>("/smart/reactivation");
  const [editing, setEditing] = React.useState<Draft | null>(null);
  const [running, setRunning] = React.useState<string | null>(null);
  if (error) return <LoadError onRetry={reload} />;
  const run = async (r: Rule) => {
    setRunning(r.id);
    try {
      const res = await api<{ stats: { added: number; blocked: number } }>(`/smart/reactivation/${r.id}/run`, { method: "POST" });
      toast(t("ran", { added: f.number(res.stats.added), blocked: f.number(res.stats.blocked) }));
      reload();
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setRunning(null);
    }
  };
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-muted">{t("description")}</p>
        {canEdit && (
          <Button onClick={() => setEditing({ ...EMPTY })}>
            <Plus aria-hidden /> {t("new")}
          </Button>
        )}
      </div>
      {!data ? (
        <Skeleton className="h-48 rounded-[var(--radius-card)]" />
      ) : data.length === 0 ? (
        <Card>
          <EmptyState
            icon={RefreshCw}
            title={t("emptyTitle")}
            description={t("emptyText")}
            action={canEdit ? <Button onClick={() => setEditing({ ...EMPTY })}>{t("new")}</Button> : undefined}
          />
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {data.map((r) => (
            <Card key={r.id} className={cn("flex flex-col gap-4 p-5 animate-slide-up", !r.enabled && "opacity-70")}>
              <div className="flex items-start gap-3">
                <div className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                  <RefreshCw className="size-5" aria-hidden />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold">{r.name}</p>
                  <p className="text-xs text-muted">
                    {t("every")}: <span className="tabular">{f.number(r.every_days)}</span> · {t(`purposes.${r.purpose}`)}
                  </p>
                </div>
                <Badge tone={r.enabled ? "success" : "neutral"} icon={r.enabled ? Power : PowerOff}>{r.enabled ? t("enabled") : tc("off")}</Badge>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Badge tone="accent">{t("eligible", { count: f.number(r.eligible_now) })}</Badge>
                <span className="text-xs text-subtle">{r.last_run_at ? t("lastRun", { when: f.ago(r.last_run_at) }) : t("never")}</span>
              </div>
              {r.last_run_at && (
                <p className="text-xs text-muted">
                  {t("stats", {
                    added: f.number(r.last_stats.added ?? 0),
                    reopened: f.number(r.last_stats.reopened ?? 0),
                    blocked: f.number(r.last_stats.blocked ?? 0),
                  })}
                </p>
              )}
              <div className="flex flex-wrap gap-2 border-t border-border pt-3">
                {canEdit && (
                  <Button size="sm" onClick={() => run(r)} loading={running === r.id}>
                    <Play aria-hidden /> {t("runNow")}
                  </Button>
                )}
                {r.campaign_id && (
                  <Link href={`/campaigns/${r.campaign_id}`} className="inline-flex h-8 items-center rounded-xl px-3 text-sm text-accent hover:bg-surface-muted">
                    {t("openCampaign")}
                  </Link>
                )}
                {canEdit && (
                  <>
                    <Button size="sm" variant="ghost" onClick={() => setEditing({ ...r })} aria-label={r.name}>
                      <Pencil aria-hidden />
                    </Button>
                    <ConfirmButton
                      size="sm"
                      variant="ghost"
                      aria-label={tc("delete")}
                      onConfirm={async () => {
                        await api(`/smart/reactivation/${r.id}`, { method: "DELETE" });
                        reload();
                      }}
                    >
                      <Trash2 aria-hidden />
                    </ConfirmButton>
                  </>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}
      <RuleSheet draft={editing} onClose={() => setEditing(null)} onSaved={reload} />
    </div>
  );
}
