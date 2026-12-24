"use client";
import {
  Bell,
  CalendarCheck,
  ClipboardList,
  Clock,
  ListChecks,
  Mail,
  MessageCircle,
  MessageSquareText,
  Mic,
  PhoneCall,
  PhoneMissed,
  PhoneOutgoing,
  Tag,
  UserPlus,
  type LucideIcon,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { Automation, AutomationAction, AutomationCondition } from "@/components/phase3/types";
import { minutesToParts } from "@/components/phase3/shared";
export { minutesBeforeOk, stepProblem } from "@/lib/automation-checks";

export const TRIGGER_ICON: Record<string, LucideIcon> = {
  call_outcome: PhoneCall,
  no_answer: PhoneMissed,
  callback_due: Clock,
  contact_created: UserPlus,
  tag_added: Tag,
  message_received: MessageCircle,
  meeting_booked: CalendarCheck,
};

export const ACTION_ICON: Record<string, LucideIcon> = {
  send_sms: MessageSquareText,
  send_whatsapp: MessageCircle,
  send_email: Mail,
  send_whatsapp_voice: Mic,
  schedule_call: PhoneOutgoing,
  create_task: ClipboardList,
  move_stage: ListChecks,
  add_tag: Tag,
  notify_user: Bell,
};

export const OUTCOMES = ["interested", "not_interested", "callback", "meeting", "opt_out", "wrong_number", "voicemail", "other"];
export const MESSAGE_CHANNEL: Record<string, "sms" | "whatsapp" | "email"> = {
  send_sms: "sms",
  send_whatsapp: "whatsapp",
  send_email: "email",
  send_whatsapp_voice: "whatsapp",
};
export const FIELDS = [
  "contact.city",
  "contact.source",
  "contact.score",
  "contact.stage_id",
  "contact.tags",
  "contact.full_name",
  "contact.email",
  "contact.phone",
  "event.outcome",
  "event.channel",
];
/** A recipe picked on the list travels to the editor through sessionStorage (no long URLs). */
export const RECIPE_KEY = "nida.automation.recipe";

export const NO_VALUE_OPS = ["exists", "not_exists"];

export type Draft = Pick<Automation, "name" | "enabled" | "trigger" | "trigger_config" | "conditions" | "actions" | "respect_hours">;

export const EMPTY: Draft = { name: "", enabled: true, trigger: "no_answer", trigger_config: {}, conditions: [], actions: [], respect_hours: true };

/** Ready-made recipes: a good starting point for most businesses (the owner edits the text). */
export function useRecipes(): { key: string; draft: Draft }[] {
  const tr = useTranslations("automations.recipes");
  // Placeholders stay as {{...}}: they are filled in for each customer when the message is sent.
  const t = (key: string) => tr(key, { name: "{{first_name}}", company: "{{company}}" });
  return [
    {
      key: "noAnswer",
      draft: {
        ...EMPTY,
        name: t("noAnswer.name"),
        trigger: "no_answer",
        actions: [
          { type: "send_sms", delay_minutes: 10, body: t("noAnswer.sms") },
          { type: "send_whatsapp", delay_minutes: 1440, body: t("noAnswer.whatsapp") },
        ],
      },
    },
    {
      key: "interested",
      draft: {
        ...EMPTY,
        name: t("interested.name"),
        trigger: "call_outcome",
        trigger_config: { outcomes: ["interested"] },
        actions: [
          { type: "notify_user", delay_minutes: 0, title: t("interested.title") },
          { type: "create_task", delay_minutes: 0, title: t("interested.task") },
        ],
      },
    },
    {
      key: "meeting",
      draft: {
        ...EMPTY,
        name: t("meeting.name"),
        trigger: "meeting_booked",
        actions: [{ type: "send_whatsapp", delay_minutes: 0, body: t("meeting.whatsapp") }],
      },
    },
    {
      key: "newLead",
      draft: {
        ...EMPTY,
        name: t("newLead.name"),
        trigger: "contact_created",
        actions: [{ type: "schedule_call", delay_minutes: 5 }],
      },
    },
  ];
}

/** "Wait 1 day" style label for a delay in minutes. */
export function useDelayLabel() {
  const t = useTranslations("automations");
  return (m: number | undefined) => {
    if (!m) return t("delay.now");
    const p = minutesToParts(m);
    return t("delay.after", { n: p.n, unit: t(`units.${p.unit}`, { n: p.n }) });
  };
}

/** One-line summary of a rule: "When a call ends with Interested → 2 steps". */
export function useTriggerText() {
  const t = useTranslations("automations");
  const tcs = useTranslations("calls");
  const ti = useTranslations("inbox");
  const sep = useLocale() === "ar" ? "، " : ", ";
  return (a: Pick<Automation, "trigger" | "trigger_config">) => {
    const cfg = (a.trigger_config ?? {}) as Record<string, unknown>;
    const base = t(`trigger.${a.trigger}`);
    if (a.trigger === "call_outcome" && Array.isArray(cfg.outcomes) && cfg.outcomes.length)
      return `${base}: ${(cfg.outcomes as string[]).map((o) => (tcs.has(`outcome.${o}`) ? tcs(`outcome.${o}`) : o)).join(sep)}`;
    if (a.trigger === "message_received" && Array.isArray(cfg.channels) && cfg.channels.length)
      return `${base}: ${(cfg.channels as string[]).map((c) => ti(`channel.${c}`)).join(sep)}`;
    if (a.trigger === "callback_due" && cfg.minutes_before) return `${base} (${t("minutesBefore", { n: Number(cfg.minutes_before) })})`;
    return base;
  };
}

/** Turn the editable condition value into what the API expects. */
export function cleanCondition(c: AutomationCondition): AutomationCondition {
  if (NO_VALUE_OPS.includes(c.op)) return { field: c.field, op: c.op };
  if (c.op === "in" && typeof c.value === "string")
    return {
      ...c,
      value: c.value
        .split(/[,،]/)
        .map((x) => x.trim())
        .filter(Boolean),
    };
  if ((c.op === "gte" || c.op === "lte") && c.value !== "" && !Number.isNaN(Number(c.value))) return { ...c, value: Number(c.value) };
  return c;
}

export function cleanAction(a: AutomationAction): AutomationAction {
  const out: AutomationAction = { ...a, delay_minutes: Math.max(0, Math.round(Number(a.delay_minutes) || 0)) };
  // Text of only spaces counts as empty (a task titled "   " is no use to anyone).
  for (const k of Object.keys(out) as (keyof AutomationAction)[]) {
    const v = out[k];
    if (typeof v === "string") (out as Record<string, unknown>)[k] = v.trim();
  }
  for (const k of Object.keys(out) as (keyof AutomationAction)[]) if (out[k] === "" || out[k] === undefined) delete out[k];
  if (a.type in MESSAGE_CHANNEL && a.type !== "send_whatsapp_voice" && a.template_id) {
    delete out.body;
    delete out.subject;
  }
  return out;
}
