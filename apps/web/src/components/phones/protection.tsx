"use client";
import { Activity, AlertTriangle, CheckCircle2, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { Incident, Protection } from "@/components/calls/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { splitList } from "@/lib/lists";

const KINDS = ["voice_worker_down", "simbox_unreachable", "simbox_silent", "line_down", "stuck_calls", "sim_rested"] as const;
const ACTIONS = ["restart", "reset", "finish", "hangup"] as const;

/** 3.14: open watchdog incidents (stuck calls, silent SIM Box, unregistered modem...). */
export function IncidentsCard({ incidents, lineNames }: { incidents: Incident[] | null; lineNames: Record<string, string> }) {
  const t = useTranslations("phones.incidents");
  const f = useFormat();
  if (!incidents) return null;
  const open = incidents.filter((i) => i.status === "open");
  if (!open.length) {
    return (
      <Card className="mb-5 flex items-center gap-3 p-4 text-sm text-muted">
        <CheckCircle2 className="size-5 shrink-0 text-success" />
        <span>
          <span className="font-medium text-fg">{t("title")}</span> · {t("allClear")}
        </span>
      </Card>
    );
  }
  return (
    <Card className="mb-5 flex flex-col gap-3 border-warning/40 p-5" role="status">
      <p className="flex items-center gap-2 font-semibold">
        <AlertTriangle className="size-5 text-warning" /> {t("title")}
      </p>
      <ul className="flex flex-col gap-2">
        {open.map((i) => {
          const kind = (KINDS as readonly string[]).includes(i.kind) ? i.kind : "line_down";
          const acts = i.actions
            .map((a) => a.action)
            .filter((a): a is (typeof ACTIONS)[number] => (ACTIONS as readonly string[]).includes(a));
          return (
            <li key={i.id} className="rounded-xl bg-surface-muted px-4 py-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{t(`kinds.${kind}`)}</span>
                {lineNames[i.target] && <Badge>{lineNames[i.target]}</Badge>}
                <span className="text-xs text-subtle">{t("since", { ago: f.ago(i.opened_at) })}</span>
                {i.count > 1 && <span className="text-xs text-subtle">· {t("times", { count: i.count })}</span>}
              </div>
              {i.detail && <p className="mt-1 text-muted">{i.detail}</p>}
              {acts.length > 0 && (
                <p className="mt-1 flex items-center gap-1.5 text-xs text-muted">
                  <Activity className="size-3.5" /> {t("selfHeal", { actions: acts.map((a) => t(`actions.${a}`)).join("، ") })}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

type Draft = Omit<Protection, "alert_whatsapp" | "alert_emails"> & { alert_whatsapp: string; alert_emails: string };

function toDraft(p: Protection): Draft {
  return { ...p, alert_whatsapp: p.alert_whatsapp.join(", "), alert_emails: p.alert_emails.join(", ") };
}

/** 3.9 / 3.10 / 3.14 settings for the whole company (admins edit, everyone can read). */
export function ProtectionCard({ value, canEdit, onSaved }: { value: Protection; canEdit: boolean; onSaved: (p: Protection) => void }) {
  const t = useTranslations("phones.protection");
  const toast = useToast();
  const errorText = useErrorText();
  // The page mounts this once the settings are loaded; after a save the form already shows them.
  const [draft, setDraft] = React.useState<Draft>(() => toDraft(value));
  const [busy, setBusy] = React.useState(false);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => ({ ...d, [k]: v }));
  const num = (k: keyof Draft, label: string, min: number, max: number, disabled: boolean) => (
    <Field label={label} htmlFor={`pr-${k}`}>
      <Input
        id={`pr-${k}`}
        type="number"
        min={min}
        max={max}
        disabled={disabled || !canEdit}
        value={draft[k] as number}
        onChange={(e) => set(k, Number(e.target.value) as never)}
      />
    </Field>
  );

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const saved = await api<Protection>("/lines/protection", {
        method: "PUT",
        body: { ...draft, alert_whatsapp: splitList(draft.alert_whatsapp), alert_emails: splitList(draft.alert_emails) },
      });
      onSaved(saved);
      setDraft(toDraft(saved));
      toast(t("saved"));
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  }

  const section = (title: string, body: string, key: "missed_call_callback" | "reputation_enabled" | "watchdog_alerts", children: React.ReactNode) => (
    <div className="flex flex-col gap-3 rounded-2xl border border-border p-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="font-medium">{title}</p>
          <p className="text-sm text-muted">{body}</p>
        </div>
        <Switch checked={draft[key]} onChange={(v) => set(key, v)} disabled={!canEdit} label={title} />
      </div>
      {children}
    </div>
  );

  return (
    <Card className="mt-5 p-5">
      <div className="mb-4 flex items-start gap-3">
        <div className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
          <ShieldCheck className="size-5" />
        </div>
        <div>
          <p className="font-semibold">{t("title")}</p>
          <p className="text-sm text-muted">{t("subtitle")}</p>
        </div>
      </div>
      <form onSubmit={save} className="flex flex-col gap-4">
        {section(
          t("missedTitle"),
          t("missedBody"),
          "missed_call_callback",
          <div className="grid gap-3 sm:grid-cols-2">{num("missed_call_window_minutes", t("missedWindow"), 5, 1440, !draft.missed_call_callback)}</div>,
        )}
        {section(
          t("reputationTitle"),
          t("reputationBody"),
          "reputation_enabled",
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {num("reputation_min_answer_rate", t("minRate"), 1, 90, !draft.reputation_enabled)}
            {num("reputation_min_sample", t("minSample"), 5, 500, !draft.reputation_enabled)}
            {num("reputation_window_calls", t("windowCalls"), 5, 500, !draft.reputation_enabled)}
            {num("reputation_rest_hours", t("restHours"), 1, 168, !draft.reputation_enabled)}
          </div>,
        )}
        {section(
          t("alertsTitle"),
          t("alertsBody"),
          "watchdog_alerts",
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("alertWhatsapp")} htmlFor="pr-wa" hint={t("recipientsHint")}>
              <Input id="pr-wa" dir="ltr" inputMode="tel" placeholder="+9665xxxxxxxx" disabled={!canEdit} value={draft.alert_whatsapp} onChange={(e) => set("alert_whatsapp", e.target.value)} />
            </Field>
            <Field label={t("alertEmails")} htmlFor="pr-em">
              <Input id="pr-em" dir="ltr" inputMode="email" placeholder="owner@company.sa" disabled={!canEdit} value={draft.alert_emails} onChange={(e) => set("alert_emails", e.target.value)} />
            </Field>
          </div>,
        )}
        {canEdit && (
          <Button type="submit" loading={busy} className="self-start">
            {t("save")}
          </Button>
        )}
      </form>
    </Card>
  );
}
