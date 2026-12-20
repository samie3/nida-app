"use client";
import { Pencil } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { Campaign, Line } from "@/components/calls/types";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Agent = { id: string; name: string };
type Form = Pick<
  Campaign,
  | "name"
  | "reason"
  | "days"
  | "window_start"
  | "window_end"
  | "line_ids"
  | "daily_limit"
  | "max_concurrent"
  | "max_attempts"
  | "retry_minutes"
  | "no_answer_action"
  | "voicemail_action"
> & { agent_id: string };

const pick = (c: Campaign): Form => ({
  name: c.name,
  reason: c.reason,
  agent_id: c.agent_id ?? "",
  days: c.days,
  window_start: c.window_start,
  window_end: c.window_end,
  line_ids: c.line_ids,
  daily_limit: c.daily_limit,
  max_concurrent: c.max_concurrent,
  max_attempts: c.max_attempts,
  retry_minutes: c.retry_minutes,
  no_answer_action: c.no_answer_action,
  voicemail_action: c.voicemail_action,
});

const chip = (on: boolean) =>
  cn("rounded-full border px-3.5 py-1.5 text-sm transition", on ? "border-accent bg-accent text-accent-fg" : "border-border hover:bg-surface-muted");

/** "Edit" button + side sheet: change a campaign's name, agent, schedule, lines and retry rules (PATCH /campaigns/{id}). */
export function CampaignEdit({ campaign, onSaved }: { campaign: Campaign; onSaved: () => void }) {
  const t = useTranslations("campaigns.wizard");
  const tp = useTranslations("campaigns");
  const td = useTranslations("days");
  const tc = useTranslations("common");
  const toast = useToast();
  const errorText = useErrorText();
  const [open, setOpen] = React.useState(false);
  const [form, setForm] = React.useState<Form>(() => pick(campaign));
  const [saving, setSaving] = React.useState(false);
  const lines = useApi<Line[]>(open ? "/lines" : null);
  const agents = useApi<Agent[]>(open ? "/agents" : null);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((s) => ({ ...s, [k]: v }));
  const valid = form.name.trim().length > 0 && form.days.length > 0 && form.window_start < form.window_end;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setSaving(true);
    try {
      await api(`/campaigns/${campaign.id}`, {
        method: "PATCH",
        body: {
          ...form,
          agent_id: form.agent_id || null,
          daily_limit: Number(form.daily_limit),
          max_concurrent: Number(form.max_concurrent),
          max_attempts: Number(form.max_attempts),
          retry_minutes: Number(form.retry_minutes),
        },
      });
      toast(tc("saved"));
      setOpen(false);
      onSaved();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <Button
        variant="secondary"
        size="icon"
        aria-label={tc("edit")}
        title={tc("edit")}
        onClick={() => {
          setForm(pick(campaign));
          setOpen(true);
        }}
      >
        <Pencil />
      </Button>
      <Sheet open={open} onClose={() => setOpen(false)} title={tp("edit")} description={campaign.name} closeLabel={tc("close")}>
        <form onSubmit={save} className="flex flex-col gap-5">
          <Field label={t("name")} htmlFor="ce-name">
            <Input id="ce-name" required maxLength={200} value={form.name} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label={t("reason")} htmlFor="ce-reason" hint={t("reasonHint")}>
            <Textarea id="ce-reason" maxLength={500} value={form.reason} onChange={(e) => set("reason", e.target.value)} className="min-h-20" />
          </Field>
          {!!agents.data?.length && (
            <Field label={t("agent")} htmlFor="ce-agent">
              <Select id="ce-agent" value={form.agent_id} onChange={(e) => set("agent_id", e.target.value)}>
                <option value="">{t("agentDefault")}</option>
                {agents.data.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <div className="flex flex-col gap-2">
            <span className="text-sm font-medium">{t("days")}</span>
            <div className="flex flex-wrap gap-2">
              {[6, 0, 1, 2, 3, 4, 5].map((d) => {
                const on = form.days.includes(d);
                return (
                  <button key={d} type="button" aria-pressed={on} onClick={() => set("days", on ? form.days.filter((x) => x !== d) : [...form.days, d].sort())} className={chip(on)}>
                    {td(String(d))}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("windowStart")} htmlFor="ce-ws">
              <Input id="ce-ws" type="time" dir="ltr" value={form.window_start} onChange={(e) => set("window_start", e.target.value)} />
            </Field>
            <Field label={t("windowEnd")} htmlFor="ce-we">
              <Input id="ce-we" type="time" dir="ltr" value={form.window_end} onChange={(e) => set("window_end", e.target.value)} aria-invalid={form.window_start >= form.window_end} />
            </Field>
          </div>
          {!!lines.data?.length && (
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium">{t("lines")}</span>
              <div className="flex flex-wrap gap-2">
                <button type="button" aria-pressed={form.line_ids.length === 0} onClick={() => set("line_ids", [])} className={chip(form.line_ids.length === 0)}>
                  {t("allLines")}
                </button>
                {lines.data.map((l) => {
                  const on = form.line_ids.includes(l.id);
                  return (
                    <button key={l.id} type="button" aria-pressed={on} onClick={() => set("line_ids", on ? form.line_ids.filter((x) => x !== l.id) : [...form.line_ids, l.id])} className={chip(on)}>
                      {l.name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("dailyLimit")} htmlFor="ce-dl">
              <Input id="ce-dl" type="number" min={1} max={5000} value={form.daily_limit} onChange={(e) => set("daily_limit", Number(e.target.value))} />
            </Field>
            <Field label={t("maxConcurrent")} htmlFor="ce-mc">
              <Input id="ce-mc" type="number" min={1} max={50} value={form.max_concurrent} onChange={(e) => set("max_concurrent", Number(e.target.value))} />
            </Field>
            <Field label={t("maxAttempts")} htmlFor="ce-ma">
              <Input id="ce-ma" type="number" min={1} max={10} value={form.max_attempts} onChange={(e) => set("max_attempts", Number(e.target.value))} />
            </Field>
            <Field label={t("retryMinutes")} htmlFor="ce-rm">
              <Input id="ce-rm" type="number" min={5} max={10080} value={form.retry_minutes} onChange={(e) => set("retry_minutes", Number(e.target.value))} />
            </Field>
          </div>
          <Field label={t("noAnswer")} htmlFor="ce-na">
            <Select id="ce-na" value={form.no_answer_action} onChange={(e) => set("no_answer_action", e.target.value as Form["no_answer_action"])}>
              <option value="retry">{t("noAnswerRetry")}</option>
              <option value="skip">{t("noAnswerSkip")}</option>
            </Select>
          </Field>
          <Field label={t("voicemail")} htmlFor="ce-vm">
            <Select id="ce-vm" value={form.voicemail_action} onChange={(e) => set("voicemail_action", e.target.value as Form["voicemail_action"])}>
              <option value="retry">{t("vmRetry")}</option>
              <option value="hangup">{t("vmHangup")}</option>
              <option value="message">{t("vmMessage")}</option>
            </Select>
          </Field>
          <Button type="submit" size="lg" loading={saving} disabled={!valid}>
            {tc("save")}
          </Button>
        </form>
      </Sheet>
    </>
  );
}
