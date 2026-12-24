"use client";
import { Crown, FlaskConical, Plus, Square, Trophy } from "lucide-react";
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
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { fieldsOk } from "@/lib/validity";
import { Bar, LoadError } from "./shared";
import type { AbTest, AgentLite, CampaignLite } from "./types";

const OUTCOMES = ["meeting", "interested", "callback", "not_interested", "opt_out", "wrong_number", "voicemail", "other"] as const;

type VariantDraft = { agent_id: string; version: string };
type Draft = {
  campaign_id: string;
  variants: [VariantDraft, VariantDraft];
  goal_outcomes: string[];
  auto_winner: boolean;
  apply_winner: boolean;
  min_per_variant: number;
  confidence: number;
};
const EMPTY: Draft = {
  campaign_id: "",
  variants: [
    { agent_id: "", version: "" },
    { agent_id: "", version: "" },
  ],
  goal_outcomes: ["meeting", "interested"],
  auto_winner: true,
  apply_winner: true,
  min_per_variant: 30,
  confidence: 0.95,
};

function Versions({ agentId, value, onChange, id }: { agentId: string; value: string; onChange: (v: string) => void; id: string }) {
  const t = useTranslations("smart.ab");
  const { data } = useApi<{ version: number; note: string; current: boolean }[]>(agentId ? `/agents/${agentId}/versions` : null);
  return (
    <Select id={id} value={value} onChange={(e) => onChange(e.target.value)} disabled={!agentId}>
      <option value="">{t("current")}</option>
      {(data ?? [])
        .slice()
        .reverse()
        .map((v) => (
          <option key={v.version} value={String(v.version)}>
            v{v.version}
            {v.note ? ` · ${v.note}` : ""}
          </option>
        ))}
    </Select>
  );
}

function NewTest({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: () => void }) {
  const t = useTranslations("smart.ab");
  const tc = useTranslations("smart.common");
  const toast = useToast();
  const errText = useErrorText();
  const agents = useApi<AgentLite[]>(open ? "/agents" : null);
  const campaigns = useApi<CampaignLite[]>(open ? "/campaigns" : null);
  const [d, setD] = React.useState<Draft>(EMPTY);
  const [busy, setBusy] = React.useState(false);
  const boxRef = React.useRef<HTMLDivElement>(null);
  // Start from an empty draft every time the sheet opens (state adjusted during render, no effect).
  const [wasOpen, setWasOpen] = React.useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) setD(EMPTY);
  }
  const setVariant = (i: 0 | 1, v: Partial<VariantDraft>) => {
    const next = [...d.variants] as Draft["variants"];
    next[i] = { ...next[i], ...v };
    setD({ ...d, variants: next });
  };
  const valid = d.campaign_id && d.variants[0].agent_id && d.variants[1].agent_id && d.goal_outcomes.length > 0;
  const submit = async () => {
    if (!fieldsOk(boxRef.current)) return;
    setBusy(true);
    try {
      await api("/smart/ab-tests", {
        method: "POST",
        body: {
          campaign_id: d.campaign_id,
          variants: d.variants.map((v, i) => ({ key: i === 0 ? "A" : "B", agent_id: v.agent_id, version: v.version ? Number(v.version) : null })),
          goal_outcomes: d.goal_outcomes,
          auto_winner: d.auto_winner,
          apply_winner: d.apply_winner,
          min_per_variant: d.min_per_variant,
          confidence: d.confidence,
        },
      });
      onCreated();
      onClose();
    } catch (e) {
      const code = e instanceof ApiError ? e.detail : "";
      toast(["test_already_running", "variants_identical", "invalid_version"].includes(code) ? t(`errors.${code}`) : errText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={t("new")}
      description={t("description")}
      closeLabel={tc("close")}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            {tc("cancel")}
          </Button>
          <Button onClick={submit} loading={busy} disabled={!valid}>
            {t("create")}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4" ref={boxRef}>
        <Field label={t("campaign")} htmlFor="ab-camp">
          <Select id="ab-camp" value={d.campaign_id} onChange={(e) => setD({ ...d, campaign_id: e.target.value })}>
            <option value="">{t("chooseCampaign")}</option>
            {(campaigns.data ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </Field>
        {([0, 1] as const).map((i) => (
          <Card key={i} className="flex flex-col gap-3 p-4">
            <p className="flex items-center gap-2 text-sm font-semibold">
              <span className={cn("flex size-6 items-center justify-center rounded-lg text-xs text-white", i === 0 ? "bg-accent" : "bg-warning")}>
                {i === 0 ? "A" : "B"}
              </span>
              {t("variant", { key: i === 0 ? "A" : "B" })}
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t("agent")} htmlFor={`ab-agent-${i}`}>
                <Select id={`ab-agent-${i}`} value={d.variants[i].agent_id} onChange={(e) => setVariant(i, { agent_id: e.target.value, version: "" })}>
                  <option value="">—</option>
                  {(agents.data ?? []).map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label={t("version")} htmlFor={`ab-ver-${i}`}>
                <Versions id={`ab-ver-${i}`} agentId={d.variants[i].agent_id} value={d.variants[i].version} onChange={(v) => setVariant(i, { version: v })} />
              </Field>
            </div>
          </Card>
        ))}
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium">{t("goal")}</legend>
          <div className="flex flex-wrap gap-2">
            {OUTCOMES.map((o) => {
              const on = d.goal_outcomes.includes(o);
              return (
                <button
                  key={o}
                  type="button"
                  aria-pressed={on}
                  onClick={() => setD({ ...d, goal_outcomes: on ? d.goal_outcomes.filter((x) => x !== o) : [...d.goal_outcomes, o] })}
                  className={cn(
                    "rounded-full border px-3 py-1 text-xs transition-colors",
                    on ? "border-accent bg-accent-soft text-accent" : "border-border-strong text-muted hover:text-fg",
                  )}
                >
                  {t(`outcome.${o}`)}
                </button>
              );
            })}
          </div>
        </fieldset>
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-sm font-medium">{t("autoWinner")}</p>
            <p className="text-xs text-muted">{t("autoWinnerHint")}</p>
          </div>
          <Switch checked={d.auto_winner} onChange={(v) => setD({ ...d, auto_winner: v })} label={t("autoWinner")} />
        </div>
        <div className="flex items-center justify-between gap-4">
          <p className="text-sm font-medium">{t("applyWinner")}</p>
          <Switch checked={d.apply_winner} onChange={(v) => setD({ ...d, apply_winner: v })} label={t("applyWinner")} />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("minPerVariant")} htmlFor="ab-min">
            <Input id="ab-min" type="number" required min={5} max={10000} step={1} value={Number.isNaN(d.min_per_variant) ? "" : d.min_per_variant} onChange={(e) => setD({ ...d, min_per_variant: e.target.value === "" ? Number.NaN : Number(e.target.value) })} />
          </Field>
          <Field label={t("confidence")} htmlFor="ab-conf">
            <Select id="ab-conf" value={String(d.confidence)} onChange={(e) => setD({ ...d, confidence: Number(e.target.value) })}>
              {[0.9, 0.95, 0.99].map((c) => (
                <option key={c} value={String(c)}>
                  {Math.round(c * 100)}%
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </div>
    </Sheet>
  );
}

function TestCard({ test, onChange, canEdit }: { test: AbTest; onChange: () => void; canEdit: boolean }) {
  const t = useTranslations("smart.ab");
  const f = useFormat();
  const toast = useToast();
  const errText = useErrorText();
  const s = test.stats;
  const tone = test.status === "decided" ? "success" : test.status === "running" ? "accent" : "neutral";
  const act = async (path: string, body?: unknown) => {
    try {
      await api(path, { method: "POST", body });
      onChange();
    } catch (e) {
      toast(errText(e), "error");
    }
  };
  return (
    <Card className="flex flex-col gap-5 p-5 sm:p-6 animate-slide-up">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href={`/campaigns/${test.campaign_id}`} className="font-semibold tracking-tight hover:underline">
            {test.name || test.campaign_name}
          </Link>
          <p className="mt-0.5 text-xs text-muted">
            {test.goal_outcomes.map((o) => t(`outcome.${o}`)).join(" · ")}
          </p>
        </div>
        <Badge tone={tone}>{t(`status.${test.status}`)}</Badge>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        {s.variants.map((v) => {
          const isWinner = test.winner === v.key;
          const isLeader = !test.winner && s.leader === v.key;
          return (
            <div
              key={v.key}
              className={cn(
                "flex flex-col gap-3 rounded-2xl border p-4 transition-colors",
                isWinner ? "border-success bg-success-soft/40" : "border-border",
              )}
            >
              <div className="flex items-center gap-2">
                <span className={cn("flex size-7 items-center justify-center rounded-lg text-sm font-semibold text-white", v.key === "A" ? "bg-accent" : "bg-warning")}>
                  {v.key}
                </span>
                <span className="min-w-0 flex-1 truncate text-sm font-medium">{v.label}</span>
                {isWinner && (
                  <Badge tone="success">
                    <Crown className="size-3" aria-hidden /> {t("winner")}
                  </Badge>
                )}
                {isLeader && <Badge tone="accent">{t("leader")}</Badge>}
              </div>
              <div className="flex items-end justify-between">
                <span className="text-3xl font-semibold tabular">{v.rate !== null ? f.percent(v.rate) : "—"}</span>
                <span className="text-xs text-muted">{t("rate")}</span>
              </div>
              <Bar value={v.rate ?? 0} tone={isWinner ? "success" : v.key === "A" ? "accent" : "warning"} />
              <dl className="grid grid-cols-3 gap-2 text-center text-xs">
                {(["leads", "reached", "converted"] as const).map((k) => (
                  <div key={k} className="rounded-xl bg-surface-muted px-2 py-1.5">
                    <dt className="text-subtle">{t(k)}</dt>
                    <dd className="font-semibold tabular text-fg">{f.number(v[k])}</dd>
                  </div>
                ))}
              </dl>
            </div>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4 text-sm">
        <p className="text-muted">
          {test.status === "decided"
            ? test.decided_by === "auto"
              ? t("decidedAuto")
              : t("decidedUser")
            : !s.enough_data
              ? t("notEnough", { n: f.number(test.min_per_variant) })
              : s.significant
                ? t("significant")
                : t("notSignificant")}
          {s.p_value !== null && <span className="ms-2 text-xs text-subtle">{t("pValue", { p: f.percent(s.p_value) })}</span>}
        </p>
        {canEdit && test.status === "running" && (
          <div className="flex flex-wrap gap-2">
            {(["A", "B"] as const).map((k) => (
              <Button key={k} size="sm" variant="secondary" onClick={() => act(`/smart/ab-tests/${test.id}/winner`, { key: k })}>
                <Trophy aria-hidden /> {t("pick", { key: k })}
              </Button>
            ))}
            <ConfirmButton size="sm" variant="ghost" onConfirm={() => act(`/smart/ab-tests/${test.id}/stop`)}>
              <Square aria-hidden /> {t("stop")}
            </ConfirmButton>
          </div>
        )}
      </div>
    </Card>
  );
}

export function AbTestsTab() {
  const t = useTranslations("smart.ab");
  const canEdit = useCan("admin");
  const { data, error, reload } = useApi<AbTest[]>("/smart/ab-tests");
  const [open, setOpen] = React.useState(false);
  if (error) return <LoadError onRetry={reload} />;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-muted">{t("description")}</p>
        {canEdit && (
          <Button onClick={() => setOpen(true)}>
            <Plus aria-hidden /> {t("new")}
          </Button>
        )}
      </div>
      {!data ? (
        <Skeleton className="h-64 rounded-[var(--radius-card)]" />
      ) : data.length === 0 ? (
        <Card>
          <EmptyState
            icon={FlaskConical}
            title={t("emptyTitle")}
            description={t("emptyText")}
            action={canEdit ? <Button onClick={() => setOpen(true)}>{t("new")}</Button> : undefined}
          />
        </Card>
      ) : (
        data.map((test) => <TestCard key={test.id} test={test} onChange={reload} canEdit={canEdit} />)
      )}
      <NewTest open={open} onClose={() => setOpen(false)} onCreated={reload} />
    </div>
  );
}
