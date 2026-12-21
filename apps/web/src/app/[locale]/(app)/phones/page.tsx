"use client";
import { BookOpen, Cable, ChevronRight, Moon, Pencil, PhoneCall, Plus, PowerOff, Signal, SignalLow, Smartphone, Sun, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { SignalBars, usePoll } from "@/components/calls/shared";
import type { Incident, Line, Protection } from "@/components/calls/types";
import { IncidentsCard, ProtectionCard } from "@/components/phones/protection";
import { BoxCard, ConnectWizard, type SimBox } from "@/components/phones/simbox";
import { useCan } from "@/components/shell/me-context";
import { PhoneInput } from "@/components/ui/phone-input";
import { Badge, StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { useOpenParam } from "@/components/ui/fix-hint";
import { Field, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { newLineSpot } from "@/lib/lines";
import { useApi } from "@/lib/use-api";

type Draft = Partial<Line> & { id?: string };
const EMPTY: Draft = { name: "", box: "main", device: "quectel0", phone_number: "", operator: "STC", direction: "both", daily_cap: 20, rest_seconds: 90, enabled: true };

function LineCard({ line, onEdit, onTest, onWake, canEdit }: { line: Line; onEdit: () => void; onTest: () => void; onWake: () => void; canEdit: boolean }) {
  const t = useTranslations("phones");
  const tr = useTranslations("phones.reputation");
  const f = useFormat();
  const status = line.in_call ? "busy" : line.status;
  const rate = line.calls_today ? Math.round((line.answered_today / line.calls_today) * 100) : null;
  const usage = Math.min(100, (line.calls_today / Math.max(1, line.daily_cap)) * 100);
  return (
    <Card className={`flex flex-col gap-4 p-5 animate-slide-up ${line.enabled ? "" : "opacity-70"}`}>
      <div className="flex items-start gap-3">
        <div className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
          <Smartphone className="size-5" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate font-semibold">{line.name}</p>
          <p className="truncate text-xs text-subtle" dir="ltr">
            {line.box} / {line.device}
          </p>
        </div>
        {line.enabled ? (
          <StatusDot status={line.in_call ? "yellow" : line.health} label={t(`status.${status}`)} />
        ) : (
          <Badge icon={PowerOff}>{t("disabled")}</Badge>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <Phone value={line.phone_number || null} />
        {line.operator && <span className="text-muted">{line.operator}</span>}
        <span className="flex items-center gap-1.5">
          <SignalBars signal={line.signal} label={t("signal")} />
        </span>
        {line.volte !== null && <Badge tone={line.volte ? "success" : "warning"} icon={line.volte ? Signal : SignalLow}>{line.volte ? t("volteOn") : t("volteOff")}</Badge>}
        {line.in_call && <Badge tone="accent" icon={PhoneCall} className="animate-pulse">{t("inCall")}</Badge>}
        {line.resting && (
          <Badge tone="warning" icon={Moon}>
            {t("resting")}
          </Badge>
        )}
      </div>

      {line.resting && line.rested_until && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-warning-soft px-3 py-2 text-xs text-warning">
          <span>
            {tr("restingUntil", { time: f.dateTime(line.rested_until) })}
            {line.rest_reason === "low_answer_rate" && line.rest_answer_rate !== null && <> · {tr("lowRate", { rate: f.percent(line.rest_answer_rate / 100) })}</>}
            {line.rest_reason === "manual" && <> · {tr("manualRest")}</>}
          </span>
          {canEdit && (
            <Button variant="ghost" size="sm" onClick={onWake}>
              <Sun /> {tr("wake")}
            </Button>
          )}
        </div>
      )}

      <div className="flex flex-col gap-1.5">
        <div className="flex justify-between text-xs text-muted">
          <span>
            {t("callsToday")}: <span className="tabular text-fg">{f.number(line.calls_today)}</span> / {f.number(line.daily_cap)}
          </span>
          {rate !== null && (
            <span>
              {t("answerRate")}: <span className="tabular text-fg">{f.percent(rate / 100)}</span>
            </span>
          )}
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-surface-muted">
          <div className={`h-full rounded-full transition-all duration-700 ${usage >= 90 ? "bg-warning" : "bg-accent"}`} style={{ width: `${usage}%` }} />
        </div>
        <p className="flex justify-between text-xs text-muted">
          <span>{tr("recentRate")}</span>
          {line.recent_answer_rate !== null ? (
            <span>
              <span className="tabular text-fg">{f.percent(line.recent_answer_rate / 100)}</span> · {tr("recentCalls", { count: line.recent_calls })}
            </span>
          ) : (
            <span className="text-subtle">{tr("tooFew")}</span>
          )}
        </p>
      </div>

      <p className="text-xs text-subtle">
        {line.last_seen_at ? (
          t("lastSeen", { ago: f.ago(line.last_seen_at) })
        ) : (
          <Link href="/help/phones" className="text-warning underline-offset-2 hover:underline">
            {t("neverSeen")}
          </Link>
        )}
        {line.last_error && <span className="text-danger"> · {line.last_error}</span>}
      </p>

      {canEdit && (
        <div className="flex gap-2 border-t border-border pt-3">
          <Button variant="secondary" size="sm" onClick={onTest} disabled={!line.enabled || line.in_call}>
            <PhoneCall /> {t("testCall")}
          </Button>
          <Button variant="ghost" size="icon" className="ms-auto size-8" onClick={onEdit} aria-label={t("edit")} title={t("edit")}>
            <Pencil />
          </Button>
        </div>
      )}
    </Card>
  );
}

export default function PhonesPage() {
  return (
    <React.Suspense>
      <PhonesInner />
    </React.Suspense>
  );
}

function PhonesInner() {
  const t = useTranslations("phones");
  const tc = useTranslations("common");
  const tv = useTranslations("validation");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const router = useRouter();
  const tr = useTranslations("phones.reputation");
  const { data, loading, reload } = useApi<Line[]>("/lines");
  const incidents = useApi<Incident[]>("/lines/incidents");
  const protection = useApi<Protection>("/lines/protection");
  const reloadIncidents = incidents.reload;
  const boxes = useApi<SimBox[]>("/simboxes");
  const reloadBoxes = boxes.reload;
  const ts = useTranslations("simbox");
  const [connectOpen, setConnectOpen] = React.useState(false);
  const refreshAll = React.useCallback(() => {
    reloadBoxes();
    reload();
  }, [reloadBoxes, reload]);
  usePoll(reloadBoxes, 15000, !connectOpen);
  usePoll(reload, 15000);
  usePoll(reloadIncidents, 30000);
  const [draft, setDraft] = React.useState<Draft | null>(null);
  const [testLine, setTestLine] = React.useState<Line | null>(null);
  const [busy, setBusy] = React.useState(false);
  const set = (k: keyof Line, v: unknown) => setDraft((d) => ({ ...(d ?? {}), [k]: v }));
  // Deep links from hints elsewhere: /phones?open=add opens the "Add line" sheet.
  const fresh = (): Draft => ({ ...EMPTY, ...newLineSpot(data ?? []) });
  useOpenParam((what) => what === "add" && canAdmin && setDraft(fresh()));

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!draft) return;
    setBusy(true);
    const body = {
      name: draft.name,
      phone_number: draft.phone_number ?? "",
      operator: draft.operator ?? "",
      enabled: draft.enabled ?? true,
      direction: draft.direction ?? "both",
      daily_cap: Number(draft.daily_cap ?? 20),
      rest_seconds: Number(draft.rest_seconds ?? 90),
      ...(draft.id ? {} : { box: draft.box, device: draft.device }),
    };
    try {
      await api(draft.id ? `/lines/${draft.id}` : "/lines", { method: draft.id ? "PATCH" : "POST", body });
      toast(t("saved"));
      setDraft(null);
      reload();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  }

  const lineHandlers = {
    onAddLine: (box: string, device: string) => setDraft({ ...EMPTY, box, device }),
    onTestCall: (lineId: string) => {
      const line = data?.find((l) => l.id === lineId);
      if (line) setTestLine(line);
    },
    onOpenLine: (lineId: string) => {
      const line = data?.find((l) => l.id === lineId);
      if (line) setDraft({ ...line });
    },
  };

  async function wake(line: Line) {
    try {
      await api(`/lines/${line.id}/wake`, { method: "POST" });
      toast(tr("woken"));
      reload();
      reloadIncidents();
    } catch (err) {
      toast(errorText(err), "error");
    }
  }

  async function testCall(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!testLine) return;
    const to = String(new FormData(e.currentTarget).get("to") ?? "");
    setBusy(true);
    try {
      const call = await api<{ id: string }>("/calls/test", { method: "POST", body: { line_id: testLine.id, to } });
      toast(t("testStarted"));
      setTestLine(null);
      router.push(`/calls/${call.id}`);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={
          canAdmin && (
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => setDraft(fresh())} aria-label={t("add")} data-tip={t("add")}>
                <Plus /> <span className="hidden sm:inline">{t("add")}</span>
              </Button>
              <Button onClick={() => setConnectOpen(true)}>
                <Cable /> {boxes.data?.length ? ts("connectAnother") : ts("connect")}
              </Button>
            </div>
          )
        }
      />

      {boxes.data && boxes.data.length > 0 && (
        <div className="mb-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {boxes.data.map((b) => (
            <BoxCard key={b.id} box={b} canEdit={canAdmin} onChanged={refreshAll} onShowCommand={() => setConnectOpen(true)} {...lineHandlers} />
          ))}
        </div>
      )}

      {data && data.length > 0 && <IncidentsCard incidents={incidents.data} lineNames={Object.fromEntries(data.map((l) => [l.id, l.name]))} />}

      {loading && !data ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-60 rounded-[var(--radius-card)]" />
          ))}
        </div>
      ) : !data?.length ? (
        <Card>
          <EmptyState
            icon={Smartphone}
            title={t("emptyTitle")}
            description={t("emptyBody")}
            action={
              canAdmin && (
                <Button onClick={() => setConnectOpen(true)}>
                  <Cable /> {ts("connect")}
                </Button>
              )
            }
          />
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {data.map((line) => (
            <LineCard key={line.id} line={line} canEdit={canAdmin} onEdit={() => setDraft({ ...line })} onTest={() => setTestLine(line)} onWake={() => wake(line)} />
          ))}
        </div>
      )}

      {data && data.length > 0 && protection.data && <ProtectionCard value={protection.data} canEdit={canAdmin} onSaved={(p) => protection.setData(p)} />}

      <Link href="/help/phones" className="mt-5 flex items-center gap-3 rounded-[var(--radius-card)] p-4 text-sm text-muted transition hover:bg-surface-muted hover:text-fg">
        <BookOpen className="size-5 shrink-0" aria-hidden />
        <span className="flex-1">
          <span className="font-medium text-fg">{t("guide")}</span> · {t("guideBody")}
        </span>
        <ChevronRight className="size-4 shrink-0 rtl:rotate-180" aria-hidden />
      </Link>
      <ConnectWizard
        open={connectOpen}
        onClose={() => {
          setConnectOpen(false);
          refreshAll();
        }}
        boxes={boxes.data ?? []}
        onBoxesChanged={refreshAll}
        {...lineHandlers}
      />

      <Sheet open={draft !== null} onClose={() => setDraft(null)} title={draft?.id ? t("edit") : t("add")} closeLabel={tc("close")}>
        {draft && (
          <form onSubmit={save} className="flex flex-col gap-4">
            <Field label={t("name")} htmlFor="ln-name">
              <Input id="ln-name" required maxLength={120} value={draft.name ?? ""} placeholder={t("namePlaceholder")} onChange={(e) => set("name", e.target.value)} autoFocus />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label={t("box")} htmlFor="ln-box" hint={t("boxHint")}>
                <Input id="ln-box" dir="ltr" required disabled={Boolean(draft.id)} value={draft.box ?? ""} onChange={(e) => set("box", e.target.value)} pattern="[A-Za-z0-9_.\-]{1,64}" data-msg={tv("slug")} />
              </Field>
              <Field label={t("device")} htmlFor="ln-dev" hint={t("deviceHint")}>
                <Input id="ln-dev" dir="ltr" required disabled={Boolean(draft.id)} value={draft.device ?? ""} onChange={(e) => set("device", e.target.value)} pattern="[A-Za-z0-9_.\-]{1,64}" data-msg={tv("slug")} />
              </Field>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Field label={t("number")} htmlFor="ln-num">
                <PhoneInput id="ln-num" placeholder="05xxxxxxxx" maxLength={32} value={draft.phone_number ?? ""} onChange={(v) => set("phone_number", v)} />
              </Field>
              <Field label={t("operator")} htmlFor="ln-op">
                <Input id="ln-op" value={draft.operator ?? ""} onChange={(e) => set("operator", e.target.value)} />
              </Field>
            </div>
            <Field label={t("direction")} htmlFor="ln-dir">
              <Select id="ln-dir" value={draft.direction ?? "both"} onChange={(e) => set("direction", e.target.value)}>
                {(["both", "outbound", "inbound"] as const).map((d) => (
                  <option key={d} value={d}>
                    {t(`directions.${d}`)}
                  </option>
                ))}
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label={t("dailyCap")} htmlFor="ln-cap" hint={t("capHint")}>
                <Input id="ln-cap" type="number" min={1} max={1000} value={draft.daily_cap ?? 20} onChange={(e) => set("daily_cap", e.target.value)} />
              </Field>
              <Field label={t("rest")} htmlFor="ln-rest">
                <Input id="ln-rest" type="number" min={0} max={3600} value={draft.rest_seconds ?? 90} onChange={(e) => set("rest_seconds", e.target.value)} />
              </Field>
            </div>
            <label className="flex items-center justify-between rounded-xl bg-surface-muted px-4 py-3 text-sm">
              {t("enabled")}
              <Switch checked={draft.enabled ?? true} onChange={(v) => set("enabled", v)} label={t("enabled")} />
            </label>
            <Button type="submit" size="lg" loading={busy}>
              {tc("save")}
            </Button>
            {draft.id && (
              <ConfirmButton
                type="button"
                className="self-center"
                onConfirm={async () => {
                  try {
                    await api(`/lines/${draft.id}`, { method: "DELETE" });
                    toast(tc("deleted"));
                    setDraft(null);
                    reload();
                  } catch (err) {
                    toast(errorText(err), "error");
                  }
                }}
              >
                <Trash2 /> {t("deleteLine")}
              </ConfirmButton>
            )}
          </form>
        )}
      </Sheet>

      <Sheet open={testLine !== null} onClose={() => setTestLine(null)} title={t("testTitle")} description={t("testBody")} closeLabel={tc("close")}>
        <form onSubmit={testCall} className="flex flex-col gap-4">
          <Field label={t("testTo")} htmlFor="tc-to">
            <PhoneInput id="tc-to" name="to" required minLength={3} maxLength={40} placeholder="05xxxxxxxx" autoFocus />
          </Field>
          <Button type="submit" size="lg" loading={busy}>
            <PhoneCall /> {t("testStart")}
          </Button>
        </form>
      </Sheet>
    </>
  );
}
