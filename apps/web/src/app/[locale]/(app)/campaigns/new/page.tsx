"use client";
import { ArrowLeft, ArrowRight, Check, CheckCircle2, Megaphone, Play, ShieldAlert, Smartphone, Tag as TagIcon, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import type { Line, Purpose, Rules } from "@/components/calls/types";
import type { Tag } from "@/components/leads/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { FixHint } from "@/components/ui/fix-hint";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Step = "basics" | "audience" | "schedule" | "review";
const STEPS: Step[] = ["basics", "audience", "schedule", "review"];
type Preview = { total: number; eligible: number; no_consent: number; dnc: number; no_phone: number };
type Agent = { id: string; name: string };

type Form = {
  name: string;
  purpose: Purpose;
  reason: string;
  agent_id: string;
  all_contacts: boolean;
  tag_ids: string[];
  days: number[];
  window_start: string;
  window_end: string;
  line_ids: string[];
  daily_limit: number;
  max_concurrent: number;
  max_attempts: number;
  retry_minutes: number;
  no_answer_action: "retry" | "skip";
  voicemail_action: "retry" | "hangup" | "message";
  voicemail_message: string;
};

const DRAFT_KEY = "campaign-draft";

const INITIAL: Form = {
  name: "",
  purpose: "promo",
  reason: "",
  agent_id: "",
  all_contacts: false,
  tag_ids: [],
  days: [0, 1, 2, 3, 5, 6],
  window_start: "10:00",
  window_end: "20:00",
  line_ids: [],
  daily_limit: 20,
  max_concurrent: 1,
  max_attempts: 3,
  retry_minutes: 120,
  no_answer_action: "retry",
  voicemail_action: "retry",
  voicemail_message: "",
};

function Choice({ active, onClick, children, className }: { active: boolean; onClick: () => void; children: React.ReactNode; className?: string }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "flex items-center gap-3 rounded-2xl border p-4 text-start transition-all",
        active ? "border-accent bg-accent-soft/60 shadow-sm" : "border-border hover:bg-surface-muted",
        className,
      )}
    >
      {children}
    </button>
  );
}

export default function NewCampaignPage() {
  const t = useTranslations("campaigns.wizard");
  const tp = useTranslations("campaigns");
  const td = useTranslations("days");
  const tc = useTranslations("common");
  const tfix = useTranslations("fix");
  const f = useFormat();
  const locale = useLocale();
  const router = useRouter();
  const toast = useToast();
  const errorText = useErrorText();
  const [step, setStep] = React.useState<Step>("basics");
  const [form, setForm] = React.useState<Form>(INITIAL);
  // Keep the draft while the user follows a fix link (add a SIM, tag leads…) and comes back.
  React.useEffect(() => {
    const saved = sessionStorage.getItem(DRAFT_KEY);
    if (!saved) return;
    try {
      const d = JSON.parse(saved) as { form: Form; step: Step };
      // eslint-disable-next-line react-hooks/set-state-in-effect -- restore after hydration
      setForm({ ...INITIAL, ...d.form });
      setStep(d.step);
    } catch {
      sessionStorage.removeItem(DRAFT_KEY);
    }
  }, []);
  React.useEffect(() => {
    if (form !== INITIAL) sessionStorage.setItem(DRAFT_KEY, JSON.stringify({ form, step }));
  }, [form, step]);
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [busy, setBusy] = React.useState<"create" | "start" | null>(null);
  const tags = useApi<Tag[]>("/tags");
  const lines = useApi<Line[]>("/lines");
  const rules = useApi<Rules>("/compliance/rules");
  const agents = useApi<Agent[]>("/agents"); // Agent Studio (step 1.5); hidden if not available
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((s) => ({ ...s, [k]: v }));
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;
  const Fwd = locale === "ar" ? ArrowLeft : ArrowRight;
  const i = STEPS.indexOf(step);
  const hasAudience = form.all_contacts || form.tag_ids.length > 0;

  React.useEffect(() => {
    if (!hasAudience) return;
    let alive = true;
    const id = setTimeout(() => {
      api<Preview>("/campaigns/preview", { method: "POST", body: { all_contacts: form.all_contacts, tag_ids: form.tag_ids, purpose: form.purpose } })
        .then((p) => alive && setPreview(p))
        .catch(() => alive && setPreview(null));
    }, 250);
    return () => {
      alive = false;
      clearTimeout(id);
    };
  }, [form.all_contacts, form.tag_ids, form.purpose, hasAudience]);

  const canNext = step === "basics" ? form.name.trim().length > 0 : step === "audience" ? hasAudience : step === "schedule" ? form.days.length > 0 && form.window_start < form.window_end : true;

  async function create(start: boolean) {
    setBusy(start ? "start" : "create");
    try {
      const body = { ...form, agent_id: form.agent_id || null, daily_limit: Number(form.daily_limit), max_concurrent: Number(form.max_concurrent), max_attempts: Number(form.max_attempts), retry_minutes: Number(form.retry_minutes) };
      const camp = await api<{ id: string }>("/campaigns", { method: "POST", body });
      sessionStorage.removeItem(DRAFT_KEY);
      toast(t("created"));
      if (start) {
        try {
          await api(`/campaigns/${camp.id}/start`, { method: "POST" });
          toast(tp("started"));
        } catch (e) {
          toast(errorText(e), "error");
        }
      }
      router.replace(`/campaigns/${camp.id}`);
    } catch (e) {
      toast(errorText(e), "error");
      setBusy(null);
    }
  }

  const daysText = form.days.length === 7 ? tp("everyDay") : f.list(form.days.map((d) => td(String(d))));

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col">
      <Link href="/campaigns" className="mb-3 inline-flex w-fit items-center gap-1.5 text-sm text-muted transition hover:text-fg">
        <Back className="size-4" /> {tp("back")}
      </Link>
      <PageHeader title={t("title")} description={t("subtitle")} />

      {/* Stepper */}
      <ol className="mb-5 grid grid-cols-4 gap-2" aria-label={t("title")}>
        {STEPS.map((s, n) => (
          <li key={s}>
            <button
              type="button"
              disabled={n > i}
              onClick={() => setStep(s)}
              aria-current={s === step ? "step" : undefined}
              className="flex w-full flex-col gap-2 text-start disabled:cursor-default"
            >
              <span className={cn("h-1.5 rounded-full transition-colors duration-300", n <= i ? "bg-accent" : "bg-surface-muted")} />
              <span className={cn("flex items-center gap-1.5 text-xs sm:text-sm", s === step ? "font-semibold text-fg" : "text-muted")}>
                {n < i && <Check className="size-3.5 text-accent" />}
                {t(`steps.${s}`)}
              </span>
            </button>
          </li>
        ))}
      </ol>

      <Card className="animate-fade-in" key={step}>
        <CardContent className="flex flex-col gap-5 pt-5 sm:pt-6">
          {step === "basics" && (
            <>
              <Field label={t("name")} htmlFor="cp-name">
                <Input id="cp-name" autoFocus maxLength={200} value={form.name} placeholder={t("namePlaceholder")} onChange={(e) => set("name", e.target.value)} />
              </Field>
              <div className="flex flex-col gap-2">
                <span className="text-sm font-medium">{t("purpose")}</span>
                <div className="grid gap-2 sm:grid-cols-3">
                  {(["promo", "service", "reminder"] as Purpose[]).map((p) => (
                    <Choice key={p} active={form.purpose === p} onClick={() => set("purpose", p)} className="flex-col items-start gap-1">
                      <span className="text-sm font-semibold">{tp(`purpose.${p}`)}</span>
                      <span className="text-xs text-muted">{tp(`purposeHint.${p}`)}</span>
                    </Choice>
                  ))}
                </div>
              </div>
              <Field label={t("reason")} htmlFor="cp-reason" hint={t("reasonHint")}>
                <Textarea id="cp-reason" maxLength={500} value={form.reason} placeholder={t("reasonPlaceholder")} onChange={(e) => set("reason", e.target.value)} className="min-h-20" />
              </Field>
              {agents.data && agents.data.length > 0 && (
                <Field label={t("agent")} htmlFor="cp-agent">
                  <Select id="cp-agent" value={form.agent_id} onChange={(e) => set("agent_id", e.target.value)}>
                    <option value="">{t("agentDefault")}</option>
                    {agents.data.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
            </>
          )}

          {step === "audience" && (
            <>
              <span className="text-sm font-medium">{t("audience")}</span>
              <Choice active={form.all_contacts} onClick={() => set("all_contacts", !form.all_contacts)}>
                <div className="flex size-10 items-center justify-center rounded-xl bg-accent-soft text-accent">
                  <Users className="size-5" />
                </div>
                <span className="flex-1 text-sm font-medium">{t("allContacts")}</span>
                {form.all_contacts && <CheckCircle2 className="size-5 text-accent" />}
              </Choice>
              {!form.all_contacts && (
                <div className="flex flex-col gap-2">
                  <span className="flex items-center gap-1.5 text-sm text-muted">
                    <TagIcon className="size-4" /> {t("byTags")}
                  </span>
                  {tags.loading && !tags.data ? (
                    <Skeleton className="h-10" />
                  ) : !tags.data?.length ? (
                    <FixHint tone="info" icon={TagIcon} href="/import" action={tfix("importLeads")} compact>
                      {t("noTags")}
                    </FixHint>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {tags.data.map((tag) => {
                        const on = form.tag_ids.includes(tag.id);
                        return (
                          <button
                            key={tag.id}
                            type="button"
                            aria-pressed={on}
                            onClick={() => set("tag_ids", on ? form.tag_ids.filter((x) => x !== tag.id) : [...form.tag_ids, tag.id])}
                            className={cn("rounded-full border px-3.5 py-1.5 text-sm transition", on ? "border-accent bg-accent text-accent-fg" : "border-border hover:bg-surface-muted")}
                          >
                            {tag.name}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
              <PreviewBox preview={hasAudience ? preview : null} empty={!hasAudience} />
            </>
          )}

          {step === "schedule" && (
            <>
              <div className="flex flex-col gap-2">
                <span className="text-sm font-medium">{t("days")}</span>
                <div className="flex flex-wrap gap-2">
                  {[6, 0, 1, 2, 3, 4, 5].map((d) => {
                    const on = form.days.includes(d);
                    return (
                      <button
                        key={d}
                        type="button"
                        aria-pressed={on}
                        onClick={() => set("days", on ? form.days.filter((x) => x !== d) : [...form.days, d].sort())}
                        className={cn("min-w-16 rounded-xl border px-3 py-2 text-sm transition", on ? "border-accent bg-accent text-accent-fg" : "border-border hover:bg-surface-muted")}
                      >
                        {td(String(d))}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <Field label={t("windowStart")} htmlFor="cp-ws">
                  <Input id="cp-ws" type="time" dir="ltr" value={form.window_start} onChange={(e) => set("window_start", e.target.value)} />
                </Field>
                <Field label={t("windowEnd")} htmlFor="cp-we">
                  <Input id="cp-we" type="time" dir="ltr" value={form.window_end} onChange={(e) => set("window_end", e.target.value)} />
                </Field>
              </div>
              {rules.data && <p className="-mt-2 text-xs text-subtle">{t("windowHint", { start: rules.data.allowed_start, end: rules.data.allowed_end })}</p>}

              <div className="flex flex-col gap-2">
                <span className="text-sm font-medium">{t("lines")}</span>
                {lines.loading && !lines.data ? (
                  <Skeleton className="h-9" />
                ) : !lines.data?.length ? (
                  <FixHint tone="warning" icon={Smartphone} href="/phones?open=add" action={tfix("addSim")} compact>
                    {t("noLines")}
                  </FixHint>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      aria-pressed={form.line_ids.length === 0}
                      onClick={() => set("line_ids", [])}
                      className={cn("rounded-full border px-3.5 py-1.5 text-sm transition", form.line_ids.length === 0 ? "border-accent bg-accent text-accent-fg" : "border-border hover:bg-surface-muted")}
                    >
                      {t("allLines")}
                    </button>
                    {lines.data.map((l) => {
                      const on = form.line_ids.includes(l.id);
                      return (
                        <button
                          key={l.id}
                          type="button"
                          aria-pressed={on}
                          onClick={() => set("line_ids", on ? form.line_ids.filter((x) => x !== l.id) : [...form.line_ids, l.id])}
                          className={cn("rounded-full border px-3.5 py-1.5 text-sm transition", on ? "border-accent bg-accent text-accent-fg" : "border-border hover:bg-surface-muted")}
                        >
                          {l.name}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Field label={t("dailyLimit")} htmlFor="cp-dl">
                  <Input id="cp-dl" type="number" min={1} max={5000} value={form.daily_limit} onChange={(e) => set("daily_limit", Number(e.target.value))} />
                </Field>
                <Field label={t("maxConcurrent")} htmlFor="cp-mc">
                  <Input id="cp-mc" type="number" min={1} max={50} value={form.max_concurrent} onChange={(e) => set("max_concurrent", Number(e.target.value))} />
                </Field>
                <Field label={t("maxAttempts")} htmlFor="cp-ma">
                  <Input id="cp-ma" type="number" min={1} max={10} value={form.max_attempts} onChange={(e) => set("max_attempts", Number(e.target.value))} />
                </Field>
                <Field label={t("retryMinutes")} htmlFor="cp-rm">
                  <Input id="cp-rm" type="number" min={5} max={10080} value={form.retry_minutes} onChange={(e) => set("retry_minutes", Number(e.target.value))} />
                </Field>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label={t("noAnswer")} htmlFor="cp-na">
                  <Select id="cp-na" value={form.no_answer_action} onChange={(e) => set("no_answer_action", e.target.value as Form["no_answer_action"])}>
                    <option value="retry">{t("noAnswerRetry")}</option>
                    <option value="skip">{t("noAnswerSkip")}</option>
                  </Select>
                </Field>
                <Field label={t("voicemail")} htmlFor="cp-vm">
                  <Select id="cp-vm" value={form.voicemail_action} onChange={(e) => set("voicemail_action", e.target.value as Form["voicemail_action"])}>
                    <option value="retry">{t("vmRetry")}</option>
                    <option value="hangup">{t("vmHangup")}</option>
                    <option value="message">{t("vmMessage")}</option>
                  </Select>
                </Field>
              </div>
              {form.voicemail_action === "message" && (
                <Field label={t("vmText")} htmlFor="cp-vmt" hint={t("vmTextHint")}>
                  <Textarea id="cp-vmt" rows={2} maxLength={400} value={form.voicemail_message} placeholder={t("vmTextPlaceholder")} onChange={(e) => set("voicemail_message", e.target.value)} />
                </Field>
              )}
            </>
          )}

          {step === "review" && (
            <>
              <div className="flex items-start gap-3">
                <div className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                  <Megaphone className="size-6" />
                </div>
                <div>
                  <p className="text-lg font-semibold">{form.name}</p>
                  <p className="text-sm text-muted">{tp(`purpose.${form.purpose}`)}</p>
                </div>
              </div>
              <PreviewBox preview={hasAudience ? preview : null} empty={!hasAudience} />
              <p className="rounded-2xl bg-surface-muted p-4 text-sm leading-relaxed">
                {t("summary", {
                  eligible: f.number(preview?.eligible ?? 0),
                  total: f.number(preview?.total ?? 0),
                  limit: f.number(form.daily_limit),
                  days: daysText,
                })}{" "}
                <span dir="ltr">
                  {form.window_start}–{form.window_end}
                </span>
              </p>
              {form.reason && <p className="text-sm text-muted">«{form.reason}»</p>}
            </>
          )}
        </CardContent>
        <div className="flex items-center justify-between gap-2 border-t border-border p-4">
          <Button variant="ghost" disabled={i === 0} onClick={() => setStep(STEPS[i - 1])}>
            <Back /> {tc("back")}
          </Button>
          {step !== "review" ? (
            <Button disabled={!canNext} onClick={() => setStep(STEPS[i + 1])}>
              {tc("next")} <Fwd />
            </Button>
          ) : (
            <div className="flex gap-2">
              <Button variant="secondary" loading={busy === "create"} disabled={busy !== null} onClick={() => create(false)}>
                {t("create")}
              </Button>
              <Button loading={busy === "start"} disabled={busy !== null || !hasAudience || !preview?.eligible} onClick={() => create(true)}>
                <Play /> {t("createStart")}
              </Button>
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}

function PreviewBox({ preview, empty }: { preview: Preview | null; empty: boolean }) {
  const t = useTranslations("campaigns.wizard");
  const f = useFormat();
  if (empty) return <p className="rounded-2xl border border-dashed border-border-strong p-4 text-sm text-muted">{t("previewEmpty")}</p>;
  if (!preview) return <Skeleton className="h-28 rounded-2xl" />;
  const rows = [
    { k: "noConsent", v: preview.no_consent, href: "/leads?consent=false" },
    { k: "dnc", v: preview.dnc, href: "/settings?tab=calls#compliance" },
    { k: "noPhone", v: preview.no_phone, href: "/leads?no_phone=1" },
  ].filter((r) => r.v > 0);
  return (
    <div className="flex flex-col gap-3 rounded-2xl bg-surface-muted p-4 animate-fade-in">
      <p className="text-xs font-medium text-muted">{t("previewTitle")}</p>
      <div className="flex items-baseline gap-2">
        <span className="text-3xl font-semibold tabular text-success">{f.number(preview.eligible)}</span>
        <span className="text-sm text-muted">
          {t("eligible")} / {f.number(preview.total)}
        </span>
      </div>
      {rows.length > 0 && (
        <ul className="flex flex-col gap-1 text-sm">
          {rows.map((r) => (
            <li key={r.k}>
              <Link href={r.href} className="flex items-center gap-2 text-warning underline-offset-2 hover:underline">
                <ShieldAlert className="size-4" /> {t(r.k)}: <span className="tabular">{f.number(r.v)}</span>
                <ArrowRight className="size-3.5 rtl:rotate-180" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
