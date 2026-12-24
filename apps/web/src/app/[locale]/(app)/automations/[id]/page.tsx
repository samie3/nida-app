"use client";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  CheckCircle2,
  ChevronDown,
  CircleSlash,
  FlaskConical,
  History,
  Plus,
  Save,
  Search,
  Trash2,
  Workflow,
  XCircle,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import * as React from "react";
import {
  ACTION_ICON,
  cleanAction,
  cleanCondition,
  EMPTY,
  FIELDS,
  MESSAGE_CHANNEL,
  minutesBeforeOk,
  NO_VALUE_OPS,
  OUTCOMES,
  RECIPE_KEY,
  stepProblem,
  TRIGGER_ICON,
  type Draft,
} from "@/components/automations/shared";
import { minutesToParts, UNIT_MINUTES } from "@/components/phase3/shared";
import { CHANNELS, type Automation, type AutomationAction, type AutomationCondition, type AutomationRun, type Template } from "@/components/phase3/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Meta = { triggers: string[]; actions: string[]; ops: string[] };
type Named = { id: string; name: string };
type User = { id: string; full_name: string; email: string };
type Lookups = { tags: Named[]; stages: Named[]; users: User[]; templates: Template[] };
type ContactHit = { id: string; full_name: string | null; phone: string | null; email: string | null };

function Chip({ on, onClick, children, disabled }: { on: boolean; onClick: () => void; children: React.ReactNode; disabled?: boolean }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "rounded-full border px-3 py-1.5 text-xs transition disabled:opacity-60",
        on ? "border-accent bg-accent text-accent-fg" : "border-border text-muted hover:bg-surface-muted hover:text-fg",
      )}
    >
      {children}
    </button>
  );
}

function toggle<T>(list: T[], v: T): T[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
}

/* ------------------------------------------------------------------ trigger */
function TriggerEditor({ d, set, meta, lookups, disabled }: { d: Draft; set: (p: Partial<Draft>) => void; meta: Meta; lookups: Lookups; disabled: boolean }) {
  const t = useTranslations("automations");
  const tcs = useTranslations("calls");
  const ti = useTranslations("inbox");
  const te = useTranslations("errors");
  const cfg = d.trigger_config as Record<string, unknown>;
  const setCfg = (k: string, v: unknown) => set({ trigger_config: { ...cfg, [k]: v } });
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {meta.triggers.map((tr) => {
          const Icon = TRIGGER_ICON[tr] ?? Workflow;
          const on = d.trigger === tr;
          return (
            <button
              key={tr}
              type="button"
              disabled={disabled}
              aria-pressed={on}
              onClick={() => set({ trigger: tr, trigger_config: {} })}
              className={cn(
                "flex flex-col items-start gap-2 rounded-2xl border p-3 text-start text-sm transition disabled:opacity-60",
                on ? "border-accent bg-accent-soft text-fg shadow-sm" : "border-border hover:bg-surface-muted",
              )}
            >
              <Icon className={cn("size-5", on ? "text-accent" : "text-subtle")} />
              <span className="leading-tight">{t(`trigger.${tr}`)}</span>
            </button>
          );
        })}
      </div>
      <p className="text-xs text-muted">{t(`triggerHint.${d.trigger}`)}</p>
      {d.trigger === "call_outcome" && (
        <Field label={t("pickOutcomes")} hint={t("anyIfEmpty")}>
          <div className="flex flex-wrap gap-2">
            {OUTCOMES.map((o) => (
              <Chip key={o} disabled={disabled} on={((cfg.outcomes as string[]) ?? []).includes(o)} onClick={() => setCfg("outcomes", toggle((cfg.outcomes as string[]) ?? [], o))}>
                {tcs(`outcome.${o}`)}
              </Chip>
            ))}
          </div>
        </Field>
      )}
      {d.trigger === "message_received" && (
        <Field label={t("pickChannels")} hint={t("anyIfEmpty")}>
          <div className="flex flex-wrap gap-2">
            {CHANNELS.map((c) => (
              <Chip key={c} disabled={disabled} on={((cfg.channels as string[]) ?? []).includes(c)} onClick={() => setCfg("channels", toggle((cfg.channels as string[]) ?? [], c))}>
                {ti(`channel.${c}`)}
              </Chip>
            ))}
          </div>
        </Field>
      )}
      {d.trigger === "callback_due" && (
        <Field label={t("minutesBeforeLabel")} htmlFor="tr-min">
          <Input
            id="tr-min"
            type="number"
            min={0}
            max={1440}
            step={1}
            className="w-32"
            disabled={disabled}
            aria-invalid={!minutesBeforeOk(cfg.minutes_before) || undefined}
            value={String(cfg.minutes_before ?? 0)}
            onChange={(e) => setCfg("minutes_before", e.target.value === "" ? 0 : Number(e.target.value))}
          />
        </Field>
      )}
      {d.trigger === "callback_due" && !minutesBeforeOk(cfg.minutes_before) && (
        <p className="-mt-2 text-xs text-danger" role="alert">
          {te("minutes_before")}
        </p>
      )}
      {d.trigger === "contact_created" && (
        <Field label={t("sources")} htmlFor="tr-src" hint={t("sourcesHint")}>
          <Input
            id="tr-src"
            disabled={disabled}
            value={((cfg.sources as string[]) ?? []).join(", ")}
            onChange={(e) =>
              setCfg(
                "sources",
                e.target.value.split(/[,،]/).map((x) => x.trim()).filter(Boolean),
              )
            }
          />
        </Field>
      )}
      {d.trigger === "tag_added" && (
        <Field label={t("tag")} htmlFor="tr-tag" hint={t("anyIfEmpty")}>
          <Select id="tr-tag" disabled={disabled} value={String(cfg.tag_id ?? "")} onChange={(e) => setCfg("tag_id", e.target.value || undefined)}>
            <option value="">{t("anyTag")}</option>
            {lookups.tags.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </Select>
        </Field>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ conditions */
function ConditionRow({ c, onChange, onRemove, meta, lookups, disabled }: { c: AutomationCondition; onChange: (c: AutomationCondition) => void; onRemove: () => void; meta: Meta; lookups: Lookups; disabled: boolean }) {
  const t = useTranslations("automations");
  const tc = useTranslations("common");
  const value = Array.isArray(c.value) ? c.value.join(", ") : String(c.value ?? "");
  const options = c.field === "contact.stage_id" ? lookups.stages : c.field === "contact.tags" ? lookups.tags : null;
  return (
    <div className="flex flex-col gap-2 rounded-2xl bg-surface-muted p-3 sm:flex-row sm:items-center">
      <Select aria-label={t("field")} disabled={disabled} value={c.field} onChange={(e) => onChange({ ...c, field: e.target.value, value: "" })} className="sm:w-44">
        {FIELDS.map((f) => (
          <option key={f} value={f}>
            {t(`fields.${f.replace(".", "_")}`)}
          </option>
        ))}
      </Select>
      <Select aria-label={t("op")} disabled={disabled} value={c.op} onChange={(e) => onChange({ ...c, op: e.target.value })} className="sm:w-36">
        {meta.ops.map((o) => (
          <option key={o} value={o}>
            {t(`ops.${o}`)}
          </option>
        ))}
      </Select>
      {!NO_VALUE_OPS.includes(c.op) &&
        (options ? (
          <Select aria-label={t("value")} disabled={disabled} value={value} onChange={(e) => onChange({ ...c, value: e.target.value })} className="flex-1">
            <option value="">—</option>
            {options.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </Select>
        ) : (
          <Input aria-label={t("value")} dir="auto" disabled={disabled} value={value} placeholder={c.op === "in" ? t("inHint") : ""} onChange={(e) => onChange({ ...c, value: e.target.value })} className="flex-1" />
        ))}
      {!disabled && (
        <Button type="button" variant="ghost" size="icon" aria-label={tc("delete")} onClick={onRemove}>
          <Trash2 />
        </Button>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ actions */
function DelayInput({ minutes, onChange, disabled, first }: { minutes: number; onChange: (m: number) => void; disabled: boolean; first: boolean }) {
  const t = useTranslations("automations");
  const parts = minutesToParts(minutes);
  const [unit, setUnit] = React.useState<keyof typeof UNIT_MINUTES>(parts.unit);
  const n = minutes ? Math.round((minutes / UNIT_MINUTES[unit]) * 100) / 100 : 0;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
      <span>{first ? t("delay.firstLabel") : t("delay.label")}</span>
      <Input type="number" min={0} aria-label={t("delay.label")} disabled={disabled} value={String(n)} onChange={(e) => onChange(Math.round(Number(e.target.value || 0) * UNIT_MINUTES[unit]))} className="h-9 w-20" />
      <Select aria-label={t("delay.unit")} disabled={disabled} value={unit} onChange={(e) => {
        const u = e.target.value as keyof typeof UNIT_MINUTES;
        setUnit(u);
        onChange(Math.round(n * UNIT_MINUTES[u]));
      }} className="h-9 w-auto">
        {(["minutes", "hours", "days"] as const).map((u) => (
          <option key={u} value={u}>
            {t(`units.${u}`, { n: 2 })}
          </option>
        ))}
      </Select>
      {minutes === 0 && <span className="text-xs text-subtle">({t("delay.now")})</span>}
    </div>
  );
}

function ActionCard({
  a,
  index,
  count,
  onChange,
  onMove,
  onRemove,
  meta,
  lookups,
  disabled,
  error,
}: {
  error?: string | null;
  a: AutomationAction;
  index: number;
  count: number;
  onChange: (a: AutomationAction) => void;
  onMove: (dir: -1 | 1) => void;
  onRemove: () => void;
  meta: Meta;
  lookups: Lookups;
  disabled: boolean;
}) {
  const t = useTranslations("automations");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const Icon = ACTION_ICON[a.type] ?? Workflow;
  const channel = MESSAGE_CHANNEL[a.type];
  const templates = channel ? lookups.templates.filter((x) => x.channel === channel && x.enabled) : [];
  const set = (p: Partial<AutomationAction>) => onChange({ ...a, ...p });
  return (
    <div className="relative" id={`step-${index}`}>
      <div className={cn("flex flex-col gap-3 rounded-2xl border bg-surface-solid p-4 shadow-sm", error ? "border-danger" : "border-border")}>
        <div className="flex items-center gap-2">
          <span className="flex size-8 items-center justify-center rounded-xl bg-accent-soft text-xs font-semibold text-accent tabular">{index + 1}</span>
          <Icon className="size-4 text-accent" />
          <Select aria-label={t("actionType")} disabled={disabled} value={a.type} onChange={(e) => onChange({ type: e.target.value, delay_minutes: a.delay_minutes })} className="h-9 flex-1">
            {meta.actions.map((x) => (
              <option key={x} value={x}>
                {t(`action.${x}`)}
              </option>
            ))}
          </Select>
          {!disabled && (
            <div className="flex items-center">
              <Button type="button" variant="ghost" size="icon" disabled={index === 0} aria-label={t("moveUp")} onClick={() => onMove(-1)}>
                <ArrowUp />
              </Button>
              <Button type="button" variant="ghost" size="icon" disabled={index === count - 1} aria-label={t("moveDown")} onClick={() => onMove(1)}>
                <ArrowDown />
              </Button>
              <Button type="button" variant="ghost" size="icon" aria-label={tc("delete")} onClick={onRemove}>
                <Trash2 />
              </Button>
            </div>
          )}
        </div>
        <DelayInput first={index === 0} minutes={a.delay_minutes ?? 0} onChange={(m) => set({ delay_minutes: m })} disabled={disabled} />
        {error && (
          <p className="text-xs text-danger" role="alert">
            {te(error)}
          </p>
        )}
        {channel && a.type !== "send_whatsapp_voice" && (
          <>
            {templates.length > 0 && (
              <Field label={t("template")}>
                <Select disabled={disabled} value={a.template_id ?? ""} onChange={(e) => set({ template_id: e.target.value || undefined })}>
                  <option value="">{t("ownText")}</option>
                  {templates.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))}
                </Select>
              </Field>
            )}
            {!a.template_id && (
              <>
                {a.type === "send_email" && (
                  <Field label={t("subject")}>
                    <Input dir="auto" disabled={disabled} maxLength={300} value={a.subject ?? ""} onChange={(e) => set({ subject: e.target.value })} />
                  </Field>
                )}
                <Field label={t("message")} hint={t("messageHint")}>
                  <Textarea dir="auto" rows={3} disabled={disabled} maxLength={4096} value={a.body ?? ""} onChange={(e) => set({ body: e.target.value })} />
                </Field>
                <Field label={t("purpose")}>
                  <Select disabled={disabled} value={a.purpose ?? "service"} onChange={(e) => set({ purpose: e.target.value })}>
                    <option value="service">{t("purposeService")}</option>
                    <option value="promo">{t("purposePromo")}</option>
                  </Select>
                </Field>
              </>
            )}
            {channel === "whatsapp" && <p className="text-xs text-subtle">{t("waWindowHint")}</p>}
          </>
        )}
        {a.type === "send_whatsapp_voice" && (
          <Field label={t("voiceText")} hint={t("voiceHint")}>
            <Textarea dir="auto" rows={3} disabled={disabled} maxLength={1000} value={a.text ?? ""} onChange={(e) => set({ text: e.target.value })} />
          </Field>
        )}
        {a.type === "schedule_call" && <p className="text-sm text-muted">{t("scheduleCallHint")}</p>}
        {a.type === "create_task" && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("taskTitle")} className="sm:col-span-2">
              <Input dir="auto" disabled={disabled} maxLength={300} value={a.title ?? ""} onChange={(e) => set({ title: e.target.value })} />
            </Field>
            <Field label={t("assignee")}>
              <Select disabled={disabled} value={a.assignee_user_id ?? ""} onChange={(e) => set({ assignee_user_id: e.target.value || undefined })}>
                <option value="">{t("anyone")}</option>
                {lookups.users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name || u.email}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("dueIn")}>
              <Select disabled={disabled} value={String(a.due_minutes ?? "")} onChange={(e) => set({ due_minutes: e.target.value === "" ? undefined : Number(e.target.value) })}>
                <option value="">{t("noDue")}</option>
                {[60, 240, 1440, 2880, 10080].map((m) => {
                  const p = minutesToParts(m);
                  return (
                    <option key={m} value={m}>
                      {p.n} {t(`units.${p.unit}`, { n: p.n })}
                    </option>
                  );
                })}
              </Select>
            </Field>
          </div>
        )}
        {a.type === "move_stage" && (
          <Field label={t("stage")}>
            <Select disabled={disabled} value={a.stage_id ?? ""} onChange={(e) => set({ stage_id: e.target.value || undefined })}>
              <option value="">—</option>
              {lookups.stages.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </Field>
        )}
        {a.type === "add_tag" && (
          <Field label={t("tag")}>
            <Select disabled={disabled} value={a.tag_id ?? ""} onChange={(e) => set({ tag_id: e.target.value || undefined })}>
              <option value="">—</option>
              {lookups.tags.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </Field>
        )}
        {a.type === "notify_user" && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("notifyWho")}>
              <Select disabled={disabled} value={a.user_id ?? ""} onChange={(e) => set({ user_id: e.target.value || undefined })}>
                <option value="">{t("everyone")}</option>
                {lookups.users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name || u.email}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("notifyTitle")}>
              <Input dir="auto" disabled={disabled} maxLength={300} value={a.title ?? ""} onChange={(e) => set({ title: e.target.value })} />
            </Field>
            <Field label={t("notifyBody")} className="sm:col-span-2">
              <Input dir="auto" disabled={disabled} maxLength={2000} value={a.body ?? ""} onChange={(e) => set({ body: e.target.value })} />
            </Field>
          </div>
        )}
      </div>
      {index < count - 1 && <div className="mx-auto h-4 w-px bg-border-strong" aria-hidden />}
    </div>
  );
}

/* ------------------------------------------------------------------ dry run */
function DryRun({ auto }: { auto: Automation }) {
  const t = useTranslations("automations.test");
  const tcs = useTranslations("calls");
  const ti = useTranslations("inbox");
  const errorText = useErrorText();
  const [q, setQ] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [picked, setPicked] = React.useState<ContactHit | null>(null);
  const [outcome, setOutcome] = React.useState(((auto.trigger_config.outcomes as string[]) ?? [])[0] ?? "interested");
  const [channel, setChannel] = React.useState(((auto.trigger_config.channels as string[]) ?? [])[0] ?? "whatsapp");
  const [result, setResult] = React.useState<{ matches: boolean; steps: number } | null>(null);
  const [err, setErr] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  React.useEffect(() => {
    const id = setTimeout(() => setQuery(q.trim()), 300);
    return () => clearTimeout(id);
  }, [q]);
  const hits = useApi<{ items: ContactHit[] }>(query && !picked ? `/contacts?q=${encodeURIComponent(query)}&page_size=6` : null);
  const run = async () => {
    if (!picked) return;
    setBusy(true);
    setErr(null);
    try {
      const event: Record<string, string> = {};
      if (auto.trigger === "call_outcome") event.outcome = outcome;
      if (auto.trigger === "message_received") event.channel = channel;
      setResult(await api(`/automations/${auto.id}/test`, { method: "POST", body: { contact_id: picked.id, event } }));
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <FlaskConical className="size-4 text-accent" /> {t("title")}
        </CardTitle>
        <CardDescription>{t("body")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {picked ? (
          <div className="flex items-center gap-3 rounded-xl bg-surface-muted px-3 py-2 text-sm">
            <span className="flex-1 truncate font-medium">{picked.full_name || <Phone value={picked.phone ?? picked.email} />}</span>
            <Button variant="ghost" size="sm" onClick={() => (setPicked(null), setResult(null))}>
              {t("change")}
            </Button>
          </div>
        ) : (
          <div className="relative">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-subtle" />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
            {query && (
              <ul className="mt-1 flex flex-col overflow-hidden rounded-xl border border-border bg-surface-solid">
                {hits.loading && !hits.data ? (
                  <li className="px-3 py-2 text-sm text-subtle">…</li>
                ) : !hits.data?.items.length ? (
                  <li className="px-3 py-2 text-sm text-subtle">{t("noContacts")}</li>
                ) : (
                  hits.data.items.map((c) => (
                    <li key={c.id}>
                      <button className="flex w-full items-center justify-between gap-2 px-3 py-2 text-start text-sm hover:bg-surface-muted" onClick={() => (setPicked(c), setQ(""), setResult(null))}>
                        <span className="truncate">{c.full_name || "—"}</span>
                        <span className="text-xs text-subtle">
                          <Phone value={c.phone} />
                        </span>
                      </button>
                    </li>
                  ))
                )}
              </ul>
            )}
          </div>
        )}
        {auto.trigger === "call_outcome" && (
          <Field label={t("outcome")}>
            <Select value={outcome} onChange={(e) => (setOutcome(e.target.value), setResult(null))}>
              {OUTCOMES.map((o) => (
                <option key={o} value={o}>
                  {tcs(`outcome.${o}`)}
                </option>
              ))}
            </Select>
          </Field>
        )}
        {auto.trigger === "message_received" && (
          <Field label={t("channel")}>
            <Select value={channel} onChange={(e) => (setChannel(e.target.value), setResult(null))}>
              {CHANNELS.map((c) => (
                <option key={c} value={c}>
                  {ti(`channel.${c}`)}
                </option>
              ))}
            </Select>
          </Field>
        )}
        <Button variant="secondary" onClick={run} disabled={!picked} loading={busy}>
          <FlaskConical /> {t("run")}
        </Button>
        {err && <p className="text-sm text-danger">{err}</p>}
        {result && (
          <div className={cn("flex items-start gap-2 rounded-xl px-3 py-2.5 text-sm animate-fade-in", result.matches ? "bg-success-soft text-success" : "bg-surface-muted text-muted")} role="status">
            {result.matches ? <CheckCircle2 className="mt-0.5 size-4 shrink-0" /> : <CircleSlash className="mt-0.5 size-4 shrink-0" />}
            <span>{result.matches ? t("yes", { n: result.steps }) : t("no")}</span>
          </div>
        )}
        <p className="text-xs text-subtle">{t("nothingSent")}</p>
      </CardContent>
    </Card>
  );
}

/* ------------------------------------------------------------------ run log */
const RUN_TONE = { waiting: "warning", done: "success", failed: "danger", canceled: "neutral" } as const;

function RunLog({ auto }: { auto: Automation }) {
  const t = useTranslations("automations.log");
  const ta = useTranslations("automations");
  const f = useFormat();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, loading, error, reload } = useApi<AutomationRun[]>(`/automations/${auto.id}/runs?limit=50`);
  const [open, setOpen] = React.useState<string | null>(null);
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2">
          <History className="size-4 text-accent" /> {t("title")}
        </CardTitle>
        <Button variant="ghost" size="sm" onClick={reload}>
          {t("refresh")}
        </Button>
      </CardHeader>
      <CardContent>
        {error && !data ? (
          <p className="text-sm text-danger">{ta("loadError")}</p>
        ) : loading && !data ? (
          <SkeletonRows rows={3} />
        ) : !data?.length ? (
          <EmptyState icon={History} title={t("emptyTitle")} description={t("emptyBody")} />
        ) : (
          <ul className="flex flex-col divide-y divide-[var(--border)]">
            {data.map((r) => (
              <li key={r.id} className="py-2.5">
                <button className="flex w-full items-center gap-3 text-start" onClick={() => setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}>
                  <Badge tone={RUN_TONE[r.status]} icon={statusIcon(r.status)}>{t(`status.${r.status}`)}</Badge>
                  <span className="min-w-0 flex-1 truncate text-sm font-medium">{r.contact_name || "—"}</span>
                  <span className="text-xs text-subtle tabular">
                    {f.number(Math.min(r.step, auto.actions.length))}/{f.number(auto.actions.length)}
                  </span>
                  <span className="hidden text-xs text-subtle sm:inline">{f.ago(r.created_at)}</span>
                  <ChevronDown className={cn("size-4 text-subtle transition", open === r.id && "rotate-180")} />
                </button>
                {open === r.id && (
                  <div className="mt-2 flex flex-col gap-1.5 rounded-xl bg-surface-muted p-3 text-xs animate-fade-in">
                    {r.log.length === 0 && <p className="text-subtle">{t("noSteps")}</p>}
                    {r.log.map((l, i) => {
                      const ok = !["error", "failed", "blocked", "skipped"].includes(l.result);
                      return (
                        <p key={i} className="flex items-start gap-2">
                          {ok ? <CheckCircle2 className="mt-px size-3.5 shrink-0 text-success" /> : <XCircle className="mt-px size-3.5 shrink-0 text-warning" />}
                          <span className="flex-1">
                            {f.number(l.step + 1)}. {ta.has(`action.${l.action}`) ? ta(`action.${l.action}`) : l.action} — {t.has(`result.${l.result}`) ? t(`result.${l.result}`) : l.result}
                            {l.reason && <span className="text-subtle"> ({t.has(`reason.${l.reason}`) ? t(`reason.${l.reason}`) : l.reason})</span>}
                          </span>
                          <span className="text-subtle">{f.dateTime(l.at)}</span>
                        </p>
                      );
                    })}
                    {r.status === "waiting" && r.next_run_at && <p className="text-subtle">{t("next", { when: f.dateTime(r.next_run_at) })}</p>}
                    {r.error && <p className="text-danger">{t.has(`reason.${r.error}`) ? t(`reason.${r.error}`) : r.error}</p>}
                    <div className="mt-1 flex gap-2">
                      {r.contact_id && (
                        <Link href={`/leads/${r.contact_id}`} className="text-accent hover:underline">
                          {t("openContact")}
                        </Link>
                      )}
                      {r.status === "waiting" && canEdit && (
                        <button
                          className="ms-auto text-danger hover:underline"
                          onClick={async () => {
                            try {
                              await api(`/automations/${auto.id}/runs/${r.id}/cancel`, { method: "POST" });
                              toast(t("canceled"));
                              reload();
                            } catch (e) {
                              toast(errorText(e), "error");
                            }
                          }}
                        >
                          {t("cancel")}
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/* ------------------------------------------------------------------ page */
function Editor({ initial, saved, meta, lookups, onSaved }: { initial: Draft; saved: Automation | null; meta: Meta; lookups: Lookups; onSaved: (a: Automation) => void }) {
  const t = useTranslations("automations");
  const tc = useTranslations("common");
  const locale = useLocale();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const router = useRouter();
  const [d, setD] = React.useState<Draft>(initial);
  const [busy, setBusy] = React.useState(false);
  const [dirty, setDirty] = React.useState(!saved);
  const set = (p: Partial<Draft>) => (setD((x) => ({ ...x, ...p })), setDirty(true));
  const disabled = !canAdmin;
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  const setAction = (i: number, a: AutomationAction) => set({ actions: d.actions.map((x, j) => (j === i ? a : x)) });
  const move = (i: number, dir: -1 | 1) => {
    const list = [...d.actions];
    [list[i], list[i + dir]] = [list[i + dir], list[i]];
    set({ actions: list });
  };
  const te = useTranslations("errors");
  const [showErrors, setShowErrors] = React.useState(false);
  const save = async () => {
    // Check in the form first, so the step that needs fixing is marked (no round trip, no generic error).
    const bad = d.actions.findIndex((a) => stepProblem(a));
    const cfgMin = (d.trigger_config as Record<string, unknown>).minutes_before;
    if (bad >= 0 || (d.trigger === "callback_due" && !minutesBeforeOk(cfgMin))) {
      setShowErrors(true);
      toast(te(bad >= 0 ? (stepProblem(d.actions[bad]) ?? "message_required") : "minutes_before"), "error");
      if (bad >= 0) document.getElementById(`step-${bad}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
      return;
    }
    setBusy(true);
    try {
      const body = { ...d, name: d.name.trim() || t(`trigger.${d.trigger}`), conditions: d.conditions.map(cleanCondition), actions: d.actions.map(cleanAction) };
      if (saved) {
        onSaved(await api<Automation>(`/automations/${saved.id}`, { method: "PATCH", body }));
        toast(tc("saved"));
        setDirty(false);
      } else {
        const created = await api<Automation>("/automations", { method: "POST", body });
        toast(t("created"));
        router.replace(`/automations/${created.id}`);
      }
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="mb-6 flex flex-col gap-4 animate-slide-up sm:flex-row sm:items-end sm:justify-between">
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <Link href="/automations" className="flex w-fit items-center gap-1 text-sm text-muted hover:text-fg">
            <Back className="size-4" /> {t("title")}
          </Link>
          <Input
            aria-label={t("name")}
            placeholder={t("namePlaceholder")}
            disabled={disabled}
            value={d.name}
            maxLength={200}
            onChange={(e) => set({ name: e.target.value })}
            className="h-12 border-transparent bg-transparent px-0 text-2xl font-semibold tracking-tight shadow-none focus:border-border focus:px-3"
          />
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-sm">
            {d.enabled ? t("on") : t("off")}
            <Switch checked={d.enabled} onChange={(v) => set({ enabled: v })} disabled={disabled} label={t("enabled")} />
          </label>
          {saved && canAdmin && (
            <ConfirmButton
              variant="ghost"
              onConfirm={async () => {
                try {
                  await api(`/automations/${saved.id}`, { method: "DELETE" });
                  toast(tc("deleted"));
                  router.replace("/automations");
                } catch (e) {
                  toast(errorText(e), "error");
                }
              }}
            >
              <Trash2 /> {tc("delete")}
            </ConfirmButton>
          )}
          {canAdmin && (
            <Button onClick={save} loading={busy} disabled={!dirty || d.actions.length === 0}>
              <Save /> {saved ? tc("save") : t("create")}
            </Button>
          )}
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-5">
        <div className="flex flex-col gap-5 lg:col-span-3">
          <Card>
            <CardHeader>
              <CardTitle>{t("when")}</CardTitle>
            </CardHeader>
            <CardContent>
              <TriggerEditor d={d} set={set} meta={meta} lookups={lookups} disabled={disabled} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-3">
              <div className="flex flex-col gap-1">
                <CardTitle>{t("onlyIf")}</CardTitle>
                <CardDescription>{t("onlyIfHint")}</CardDescription>
              </div>
              {!disabled && d.conditions.length < 20 && (
                <Button size="sm" variant="secondary" onClick={() => set({ conditions: [...d.conditions, { field: "contact.city", op: "eq", value: "" }] })}>
                  <Plus /> {t("addCondition")}
                </Button>
              )}
            </CardHeader>
            <CardContent className="flex flex-col gap-2">
              {d.conditions.length === 0 && <p className="text-sm text-subtle">{t("noConditions")}</p>}
              {d.conditions.map((c, i) => (
                <ConditionRow
                  key={i}
                  c={c}
                  meta={meta}
                  lookups={lookups}
                  disabled={disabled}
                  onChange={(nc) => set({ conditions: d.conditions.map((x, j) => (j === i ? nc : x)) })}
                  onRemove={() => set({ conditions: d.conditions.filter((_, j) => j !== i) })}
                />
              ))}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("then")}</CardTitle>
              <CardDescription>{t("thenHint")}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col">
              {d.actions.length === 0 && <EmptyState icon={Workflow} title={t("noActionsTitle")} description={t("noActionsBody")} />}
              {d.actions.map((a, i) => (
                <ActionCard
                  key={i}
                  a={a}
                  index={i}
                  count={d.actions.length}
                  meta={meta}
                  lookups={lookups}
                  disabled={disabled}
                  error={showErrors ? stepProblem(a) : null}
                  onChange={(na) => setAction(i, na)}
                  onMove={(dir) => move(i, dir)}
                  onRemove={() => set({ actions: d.actions.filter((_, j) => j !== i) })}
                />
              ))}
              {!disabled && d.actions.length < 10 && (
                <Button variant="outline" className="mt-3 border-dashed" onClick={() => set({ actions: [...d.actions, { type: "send_whatsapp", delay_minutes: d.actions.length ? 60 : 0, body: "" }] })}>
                  <Plus /> {t("addStep")}
                </Button>
              )}
            </CardContent>
          </Card>

          <Card className="flex items-start justify-between gap-4 p-5">
            <div className="flex flex-col gap-1">
              <p className="font-medium">{t("respectHours")}</p>
              <p className="text-sm text-muted">{t("respectHoursHint")}</p>
            </div>
            <Switch checked={d.respect_hours} onChange={(v) => set({ respect_hours: v })} disabled={disabled} label={t("respectHours")} />
          </Card>
        </div>

        <div className="flex flex-col gap-5 lg:col-span-2">
          {saved ? (
            <>
              <DryRun key={`${saved.id}-${saved.trigger}`} auto={saved} />
              <RunLog auto={saved} />
            </>
          ) : (
            <Card className="p-5 text-sm text-muted">
              <FlaskConical className="mb-2 size-5 text-accent" />
              {t("saveFirst")}
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

export default function AutomationEditorPage() {
  const t = useTranslations("automations");
  const { id } = useParams<{ id: string }>();
  const isNew = id === "new";
  const meta = useApi<Meta>("/automations/meta");
  const auto = useApi<Automation>(isNew ? null : `/automations/${id}`);
  const tags = useApi<Named[]>("/tags");
  const stages = useApi<Named[]>("/pipeline/stages");
  const users = useApi<User[]>("/users");
  const templates = useApi<Template[]>("/messaging/templates");
  const [recipe] = React.useState<Draft | null>(() => {
    if (!isNew || typeof window === "undefined") return null;
    try {
      const raw = sessionStorage.getItem(RECIPE_KEY);
      return raw ? (JSON.parse(raw) as Draft) : null;
    } catch {
      return null;
    }
  });
  const saved = isNew ? null : auto.data;
  const notFound = !isNew && Boolean(auto.error) && !auto.data;

  if (meta.error) return <Card className="p-6 text-sm text-danger">{t("loadError")}</Card>;
  if (notFound) return <EmptyState icon={Workflow} title={t("notFound")} action={<Link href="/automations" className="text-accent hover:underline">{t("title")}</Link>} />;
  if (!meta.data || (!isNew && !saved))
    return (
      <Card className="p-6">
        <SkeletonRows rows={6} />
      </Card>
    );
  const lookups: Lookups = { tags: tags.data ?? [], stages: stages.data ?? [], users: users.data ?? [], templates: templates.data ?? [] };
  const initial: Draft = saved
    ? { name: saved.name, enabled: saved.enabled, trigger: saved.trigger, trigger_config: saved.trigger_config ?? {}, conditions: saved.conditions ?? [], actions: saved.actions ?? [], respect_hours: saved.respect_hours }
    : (recipe ?? EMPTY);
  return <Editor key={saved ? saved.id : "new"} initial={initial} saved={saved} meta={meta.data} lookups={lookups} onSaved={(a) => auto.setData(a)} />;
}
