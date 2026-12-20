"use client";
import { BarChart3, Check, Copy, FileText, KeyRound, Mail, MessageCircle, MessageSquareText, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { ChannelIcon } from "@/components/phase3/shared";
import { CHANNELS, type Channel, type ChannelStatus, type Template } from "@/components/phase3/types";
import { useCan } from "@/components/shell/me-context";
import { Badge, StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { useHashFocus } from "@/components/ui/fix-hint";
import { WhatsAppQrLink } from "@/components/whatsapp/qr-link";
import { cn } from "@/lib/utils";

export type MessagingSettings = {
  sms_enabled: boolean;
  whatsapp_enabled: boolean;
  email_enabled: boolean;
  sms_line_ids: string[];
  whatsapp_phone_number_id: string;
  whatsapp_verify_token?: string;
  whatsapp_app_secret_set: boolean;
  whatsapp_webhook_url: string;
  email_from_name: string;
  email_reply_to: string;
  auto_reply_opt_out: boolean;
  daily_report_enabled: boolean;
  daily_report_hour: number;
  daily_report_whatsapp: string[];
  daily_report_emails: string[];
  daily_report_last: string;
  transport: string;
};
type Line = { id: string; name: string; phone_number: string; status: string; enabled: boolean };
type Draft = Partial<MessagingSettings> & { whatsapp_app_secret?: string; wa_list?: string; email_list?: string };

const PLACEHOLDERS = ["name", "first_name", "company", "city", "phone", "email"];

function CopyField({ value, label }: { value: string; label: string }) {
  const [done, setDone] = React.useState(false);
  return (
    <div className="flex items-center gap-2">
      <Input readOnly dir="ltr" value={value} aria-label={label} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
      <Button
        type="button"
        variant="secondary"
        size="icon"
        aria-label={label}
        onClick={async () => {
          await navigator.clipboard?.writeText(value).catch(() => undefined);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        }}
      >
        {done ? <Check className="text-success" /> : <Copy />}
      </Button>
    </div>
  );
}

function ChannelHeader({ channel, title, status, on, onToggle, disabled }: { channel: Channel; title: string; status?: ChannelStatus | null; on: boolean; onToggle: (v: boolean) => void; disabled: boolean }) {
  const t = useTranslations("channels");
  const st = status?.[channel];
  const health = !st ? "unknown" : !on ? "red" : st.ready ? st.health : "unknown";
  return (
    <div className="flex items-start gap-3 p-5 pb-3">
      <span className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-accent-soft">
        <ChannelIcon channel={channel} className="size-5" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{title}</p>
        <p className="mt-0.5 flex items-center gap-2 text-xs text-muted">
          <StatusDot status={health} />
          {!on ? t("state.off") : st?.ready ? t("state.ready") : t("state.setup")}
        </p>
      </div>
      <Switch checked={on} onChange={onToggle} disabled={disabled} label={t("enable", { channel: title })} />
    </div>
  );
}

function TemplateSheet({ tpl, open, onClose, onSaved }: { tpl: Template | null; open: boolean; onClose: () => void; onSaved: () => void }) {
  const t = useTranslations("channels.templates");
  const tc = useTranslations("common");
  const ti = useTranslations("inbox");
  const toast = useToast();
  const errorText = useErrorText();
  const empty: Omit<Template, "id"> = { name: "", channel: "whatsapp", language: "ar", subject: "", body: "", purpose: "service", wa_template_name: "", wa_language: "ar", wa_params: [], enabled: true };
  const [d, setD] = React.useState<Omit<Template, "id">>(tpl ?? empty);
  const [busy, setBusy] = React.useState(false);
  const set = <K extends keyof Template>(k: K, v: Template[K]) => setD((x) => ({ ...x, [k]: v }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body = { ...d, wa_params: d.wa_params.filter(Boolean) };
      if (tpl) {
        const { channel: _channel, ...patch } = body; // eslint-disable-line @typescript-eslint/no-unused-vars
        await api(`/messaging/templates/${tpl.id}`, { method: "PATCH", body: patch });
      } else await api("/messaging/templates", { method: "POST", body });
      toast(tc("saved"));
      onSaved();
      onClose();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={tpl ? t("edit") : t("new")}
      description={t("hint")}
      closeLabel={tc("close")}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {tc("cancel")}
          </Button>
          <Button type="submit" form="tpl-form" loading={busy}>
            {tc("save")}
          </Button>
        </>
      }
    >
      <form id="tpl-form" onSubmit={save} className="flex flex-col gap-4">
        <Field label={t("name")} htmlFor="tpl-name">
          <Input id="tpl-name" required maxLength={120} value={d.name} onChange={(e) => set("name", e.target.value)} />
        </Field>
        <div className="grid grid-cols-3 gap-3">
          <Field label={t("channel")} htmlFor="tpl-ch">
            <Select id="tpl-ch" value={d.channel} disabled={Boolean(tpl)} onChange={(e) => set("channel", e.target.value as Channel)}>
              {CHANNELS.map((c) => (
                <option key={c} value={c}>
                  {ti(`channel.${c}`)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("language")} htmlFor="tpl-lang">
            <Select id="tpl-lang" value={d.language} onChange={(e) => set("language", e.target.value as "ar" | "en")}>
              <option value="ar">العربية</option>
              <option value="en">English</option>
            </Select>
          </Field>
          <Field label={t("purpose")} htmlFor="tpl-purpose">
            <Select id="tpl-purpose" value={d.purpose} onChange={(e) => set("purpose", e.target.value as "service" | "promo")}>
              <option value="service">{t("service")}</option>
              <option value="promo">{t("promo")}</option>
            </Select>
          </Field>
        </div>
        {d.purpose === "promo" && <p className="rounded-xl bg-warning-soft px-3 py-2 text-xs text-warning">{t("promoHint")}</p>}
        {d.channel === "email" && (
          <Field label={t("subject")} htmlFor="tpl-subject">
            <Input id="tpl-subject" dir="auto" maxLength={300} value={d.subject} onChange={(e) => set("subject", e.target.value)} />
          </Field>
        )}
        <Field label={t("body")} htmlFor="tpl-body" hint={t("placeholders", { list: PLACEHOLDERS.map((p) => `{{${p}}}`).join(" ") })}>
          <Textarea id="tpl-body" dir="auto" rows={6} maxLength={4096} value={d.body} onChange={(e) => set("body", e.target.value)} />
        </Field>
        {d.channel === "whatsapp" && (
          <div className="flex flex-col gap-3 rounded-2xl bg-surface-muted p-4">
            <p className="text-sm font-medium">{t("waTitle")}</p>
            <p className="text-xs text-muted">{t("waHint")}</p>
            <div className="grid grid-cols-2 gap-3">
              <Field label={t("waName")} htmlFor="tpl-wa">
                <Input id="tpl-wa" dir="ltr" placeholder="appointment_reminder" pattern="[a-z0-9_]*" value={d.wa_template_name} onChange={(e) => set("wa_template_name", e.target.value.toLowerCase())} />
              </Field>
              <Field label={t("waLanguage")} htmlFor="tpl-walang">
                <Input id="tpl-walang" dir="ltr" placeholder="ar" maxLength={16} value={d.wa_language} onChange={(e) => set("wa_language", e.target.value)} />
              </Field>
            </div>
            <Field label={t("waParams")} htmlFor="tpl-waparams" hint={t("waParamsHint")}>
              <Input id="tpl-waparams" dir="ltr" placeholder="name, company" value={d.wa_params.join(", ")} onChange={(e) => set("wa_params", e.target.value.split(",").map((x) => x.trim()))} />
            </Field>
          </div>
        )}
        <label className="flex items-center justify-between gap-3 text-sm">
          {t("enabled")}
          <Switch checked={d.enabled} onChange={(v) => set("enabled", v)} label={t("enabled")} />
        </label>
      </form>
    </Sheet>
  );
}

function TemplatesCard() {
  const t = useTranslations("channels.templates");
  const tc = useTranslations("common");
  const ti = useTranslations("inbox");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, loading, error, reload } = useApi<Template[]>("/messaging/templates");
  const [editing, setEditing] = React.useState<Template | null>(null);
  const [open, setOpen] = React.useState(false);
  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <CardTitle className="flex items-center gap-2">
            <FileText className="size-4 text-accent" /> {t("title")}
          </CardTitle>
          <CardDescription>{t("subtitle")}</CardDescription>
        </div>
        {canAdmin && (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              setEditing(null);
              setOpen(true);
            }}
          >
            <Plus /> {t("new")}
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {error && !data ? (
          <p className="text-sm text-danger">{t("loadError")}</p>
        ) : loading && !data ? (
          <SkeletonRows rows={3} />
        ) : !data?.length ? (
          <EmptyState icon={FileText} title={t("emptyTitle")} description={t("emptyBody")} />
        ) : (
          <ul className="flex flex-col divide-y divide-[var(--border)]">
            {data.map((x) => (
              <li key={x.id} className="flex items-center gap-3 py-3">
                <ChannelIcon channel={x.channel} />
                <button
                  className="min-w-0 flex-1 text-start disabled:cursor-default"
                  disabled={!canAdmin}
                  onClick={() => {
                    setEditing(x);
                    setOpen(true);
                  }}
                >
                  <p className="flex items-center gap-2 truncate text-sm font-medium">
                    {x.name}
                    {!x.enabled && <Badge>{t("off")}</Badge>}
                    {x.purpose === "promo" && <Badge tone="warning">{t("promo")}</Badge>}
                  </p>
                  <p className="truncate text-xs text-subtle" dir="auto">
                    {ti(`channel.${x.channel}`)} · {x.wa_template_name ? `${x.wa_template_name} · ` : ""}
                    {x.subject || x.body}
                  </p>
                </button>
                {canAdmin && (
                  <ConfirmButton
                    size="sm"
                    aria-label={tc("delete")}
                    onConfirm={async () => {
                      try {
                        await api(`/messaging/templates/${x.id}`, { method: "DELETE" });
                        toast(tc("deleted"));
                        reload();
                      } catch (e) {
                        toast(errorText(e), "error");
                      }
                    }}
                  >
                    <Trash2 />
                  </ConfirmButton>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      {open && <TemplateSheet key={editing?.id ?? "new"} tpl={editing} open={open} onClose={() => setOpen(false)} onSaved={reload} />}
    </Card>
  );
}

/** Settings → Channels: WhatsApp, email, SMS, the daily report and message templates. */
export function ChannelsTab() {
  const t = useTranslations("channels");
  const tc = useTranslations("common");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const settings = useApi<MessagingSettings>("/messaging/settings");
  useHashFocus(!!settings.data);
  const status = useApi<ChannelStatus>("/messaging/channels");
  const lines = useApi<Line[]>("/lines");
  const [edits, setEdits] = React.useState<Draft>({});
  const [busy, setBusy] = React.useState(false);
  const d: (MessagingSettings & Draft) | null = settings.data ? { ...settings.data, ...edits } : null;
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setEdits((e) => ({ ...e, [k]: v }));

  if (settings.error && !settings.data) return <Card className="p-6 text-sm text-danger">{t("loadError")}</Card>;
  if (!d)
    return (
      <Card className="p-6">
        <SkeletonRows rows={5} />
      </Card>
    );

  const split = (s: string) => s.split(/[,\n،]/).map((x) => x.trim()).filter(Boolean);
  const dirty = Object.keys(edits).length > 0;
  const save = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    try {
      const { wa_list, email_list, ...rest } = edits;
      const body: Record<string, unknown> = { ...rest };
      if (wa_list !== undefined) body.daily_report_whatsapp = split(wa_list);
      if (email_list !== undefined) body.daily_report_emails = split(email_list);
      const saved = await api<MessagingSettings>("/messaging/settings", { method: "PUT", body });
      settings.setData(saved);
      setEdits({});
      status.reload();
      toast(tc("saved"));
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  };
  const smsLines = (lines.data ?? []).filter((l) => l.enabled);

  return (
    <div className="flex flex-col gap-5">
      {status.data?.fake && (
        <p className="flex items-center gap-2 rounded-2xl bg-warning-soft px-4 py-3 text-sm text-warning">
          <ShieldCheck className="size-4 shrink-0" /> {t("fakeMode")}
        </p>
      )}
      <form onSubmit={save} className="grid gap-5 lg:grid-cols-2">
        {/* WhatsApp */}
        <Card className="flex flex-col">
          <ChannelHeader channel="whatsapp" title={t("whatsapp.title")} status={status.data} on={d.whatsapp_enabled} onToggle={(v) => set("whatsapp_enabled", v)} disabled={!canAdmin} />
          <CardContent className="flex flex-col gap-4">
            <div id="wa-qr">
              <WhatsAppQrLink canAdmin={canAdmin} onLinked={status.reload} />
            </div>
            <div className="flex flex-col gap-1">
              <h3 className="text-sm font-semibold">{t("whatsapp.cloudTitle")}</h3>
              <p className="text-sm text-muted">{t("whatsapp.body")}</p>
            </div>
            <Field label={t("whatsapp.phoneId")} htmlFor="wa-id" hint={t("whatsapp.phoneIdHint")}>
              <Input id="wa-id" dir="ltr" inputMode="numeric" disabled={!canAdmin} value={d.whatsapp_phone_number_id} onChange={(e) => set("whatsapp_phone_number_id", e.target.value.replace(/\D/g, ""))} />
            </Field>
            <Field label={t("whatsapp.webhook")} hint={t("whatsapp.webhookHint")}>
              <CopyField value={d.whatsapp_webhook_url} label={t("copy")} />
            </Field>
            {canAdmin && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label={t("whatsapp.verifyToken")} htmlFor="wa-verify">
                  <Input id="wa-verify" dir="ltr" maxLength={120} value={d.whatsapp_verify_token ?? ""} onChange={(e) => set("whatsapp_verify_token", e.target.value)} />
                </Field>
                <Field label={t("whatsapp.appSecret")} htmlFor="wa-secret" hint={d.whatsapp_app_secret_set ? t("whatsapp.secretSet") : t("whatsapp.secretMissing")}>
                  <Input id="wa-secret" dir="ltr" type="password" autoComplete="off" maxLength={200} placeholder={d.whatsapp_app_secret_set ? "••••••••" : ""} value={d.whatsapp_app_secret ?? ""} onChange={(e) => set("whatsapp_app_secret", e.target.value)} />
                </Field>
              </div>
            )}
            <Link href="/integrations" className="flex items-center gap-2 text-sm text-accent hover:underline">
              <KeyRound className="size-4" /> {t("whatsapp.tokenLink")}
            </Link>
          </CardContent>
        </Card>

        {/* Email */}
        <Card className="flex flex-col">
          <ChannelHeader channel="email" title={t("email.title")} status={status.data} on={d.email_enabled} onToggle={(v) => set("email_enabled", v)} disabled={!canAdmin} />
          <CardContent className="flex flex-col gap-4">
            <p className="text-sm text-muted">{t("email.body")}</p>
            <Field label={t("email.fromName")} htmlFor="em-from" hint={t("email.fromNameHint")}>
              <Input id="em-from" dir="auto" maxLength={120} disabled={!canAdmin} value={d.email_from_name} onChange={(e) => set("email_from_name", e.target.value)} />
            </Field>
            <Field label={t("email.replyTo")} htmlFor="em-reply">
              <Input id="em-reply" type="email" dir="ltr" maxLength={320} disabled={!canAdmin} value={d.email_reply_to} onChange={(e) => set("email_reply_to", e.target.value)} />
            </Field>
            <p className="flex items-start gap-2 rounded-xl bg-surface-muted px-3 py-2 text-xs text-muted">
              <Mail className="mt-0.5 size-3.5 shrink-0" /> {t("email.unsubscribe")}
            </p>
            <Link href="/integrations" className="flex items-center gap-2 text-sm text-accent hover:underline">
              <KeyRound className="size-4" /> {t("email.smtpLink")}
            </Link>
          </CardContent>
        </Card>

        {/* SMS */}
        <Card className="flex flex-col">
          <ChannelHeader channel="sms" title={t("sms.title")} status={status.data} on={d.sms_enabled} onToggle={(v) => set("sms_enabled", v)} disabled={!canAdmin} />
          <CardContent className="flex flex-col gap-3">
            <p className="text-sm text-muted">{t("sms.body")}</p>
            {lines.loading && !lines.data ? (
              <SkeletonRows rows={2} />
            ) : smsLines.length === 0 ? (
              <div className="flex items-center justify-between gap-3 rounded-xl bg-surface-muted px-3 py-3 text-sm">
                <span className="text-muted">{t("sms.noLines")}</span>
                <Link href="/phones" className="shrink-0 text-accent hover:underline">
                  {t("sms.addLine")}
                </Link>
              </div>
            ) : (
              <>
                <p className="text-xs text-subtle">{t("sms.pick")}</p>
                <ul className="flex flex-col gap-2">
                  {smsLines.map((l) => {
                    const on = d.sms_line_ids.includes(l.id);
                    return (
                      <li key={l.id}>
                        <button
                          type="button"
                          disabled={!canAdmin}
                          aria-pressed={on}
                          onClick={() => set("sms_line_ids", on ? d.sms_line_ids.filter((x) => x !== l.id) : [...d.sms_line_ids, l.id])}
                          className={cn(
                            "flex w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-start text-sm transition disabled:opacity-60",
                            on ? "border-accent bg-accent-soft" : "border-border hover:bg-surface-muted",
                          )}
                        >
                          <MessageSquareText className={cn("size-4", on ? "text-accent" : "text-subtle")} />
                          <span className="flex-1 font-medium">{l.name}</span>
                          <span className="text-xs text-subtle">
                            <Phone value={l.phone_number} />
                          </span>
                          <StatusDot status={l.status === "online" || l.status === "busy" ? "green" : "unknown"} />
                        </button>
                      </li>
                    );
                  })}
                </ul>
                <p className="text-xs text-subtle">{d.sms_line_ids.length ? t("sms.only", { n: d.sms_line_ids.length }) : t("sms.any")}</p>
              </>
            )}
          </CardContent>
        </Card>

        {/* Daily report + opt-out */}
        <Card className="flex flex-col">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <BarChart3 className="size-4 text-accent" /> {t("report.title")}
            </CardTitle>
            <CardDescription>{t("report.body")}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <label className="flex items-center justify-between gap-3 text-sm font-medium">
              {t("report.enable")}
              <Switch checked={d.daily_report_enabled} onChange={(v) => set("daily_report_enabled", v)} disabled={!canAdmin} label={t("report.enable")} />
            </label>
            <Field label={t("report.hour")} htmlFor="rep-hour">
              <Select id="rep-hour" disabled={!canAdmin || !d.daily_report_enabled} value={d.daily_report_hour} onChange={(e) => set("daily_report_hour", Number(e.target.value))}>
                {Array.from({ length: 24 }, (_, h) => (
                  <option key={h} value={h}>
                    {String(h).padStart(2, "0")}:00
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("report.whatsapp")} htmlFor="rep-wa" hint={t("report.listHint")}>
              <Input id="rep-wa" dir="ltr" inputMode="tel" disabled={!canAdmin || !d.daily_report_enabled} placeholder="0501234567" value={d.wa_list ?? d.daily_report_whatsapp.join(", ")} onChange={(e) => set("wa_list", e.target.value)} />
            </Field>
            <Field label={t("report.emails")} htmlFor="rep-em" hint={t("report.listHint")}>
              <Input id="rep-em" dir="ltr" disabled={!canAdmin || !d.daily_report_enabled} placeholder="owner@company.sa" value={d.email_list ?? d.daily_report_emails.join(", ")} onChange={(e) => set("email_list", e.target.value)} />
            </Field>
            {d.daily_report_last && <p className="text-xs text-subtle">{t("report.last", { date: d.daily_report_last })}</p>}
            <div className="mt-1 flex items-start justify-between gap-3 border-t border-border pt-4">
              <div className="flex flex-col gap-0.5">
                <span className="text-sm font-medium">{t("optOut.title")}</span>
                <span className="text-xs text-muted">{t("optOut.body")}</span>
              </div>
              <Switch checked={d.auto_reply_opt_out} onChange={(v) => set("auto_reply_opt_out", v)} disabled={!canAdmin} label={t("optOut.title")} />
            </div>
          </CardContent>
        </Card>

        {canAdmin && (
          <div className={cn("sticky bottom-4 z-10 flex justify-end lg:col-span-2", !dirty && "pointer-events-none opacity-0")} aria-hidden={!dirty}>
            <div className="material flex items-center gap-3 rounded-2xl p-2 ps-4 shadow-lg">
              <span className="text-sm text-muted">{t("unsaved")}</span>
              <Button type="button" variant="ghost" onClick={() => setEdits({})}>
                {tc("cancel")}
              </Button>
              <Button type="submit" loading={busy}>
                {tc("save")}
              </Button>
            </div>
          </div>
        )}
      </form>
      <TemplatesCard />
      <p className="flex items-center gap-2 text-xs text-subtle">
        <MessageCircle className="size-3.5" /> {t("footer")}
      </p>
    </div>
  );
}
