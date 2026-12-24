"use client";
import {
  ArrowLeft,
  ArrowRight,
  Ban,
  Brain,
  Building2,
  CalendarCheck,
  CalendarX,
  CircleDot,
  FileUp,
  GitMerge,
  Mail,
  MessageCircle,
  MailOpen,
  MessageSquareText,
  PhoneCall,
  PhoneForwarded,
  PhoneOff,
  Plus,
  ShieldCheck,
  ShieldOff,
  Sparkles,
  UserPlus,
  X,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import * as React from "react";
import { ContactCalls } from "@/components/calls/contact-calls";
import { ContactPrivacy } from "@/components/privacy/contact-privacy";
import { ContactFollowUps } from "@/components/phase3/contact-activity";
import { ChannelIcon } from "@/components/phase3/shared";
import type { Channel } from "@/components/phase3/types";
import { EmailButton } from "@/components/google/email-sheet";
import { type ContactDetail, type Stage, type Tag, stageTone, stageLabel } from "@/components/leads/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { FixHint } from "@/components/ui/fix-hint";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { PhoneInput } from "@/components/ui/phone-input";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const EVENT_ICON: Record<string, typeof CircleDot> = {
  created: UserPlus,
  imported: FileUp,
  merged: GitMerge,
  note: MessageSquareText,
  consent_granted: ShieldCheck,
  consent_revoked: ShieldOff,
  stage_changed: CircleDot,
  dnc_added: Ban,
  call: PhoneCall,
  call_summary: Sparkles,
  call_transfer: PhoneForwarded,
  message: MessageCircle,
  meeting: CalendarCheck,
  meeting_canceled: CalendarX,
  email_out: Mail,
  email_in: MailOpen,
};

/** Accent colours so emails and meetings stand out in the timeline. */
const EVENT_TONE: Record<string, string> = {
  email_out: "border-accent/30 bg-accent-soft text-accent",
  email_in: "border-success/30 bg-success-soft text-success",
  meeting: "border-accent/30 bg-accent-soft text-accent",
  meeting_canceled: "border-danger/30 bg-danger-soft text-danger",
};

export default function ContactPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations("contact");
  /** Where a contact came from ("manual", "import:file", "inbound_call"…) in plain words; unknown labels (a file name) as is. */
  const sourceLabel = (s: string) => (t.has(`sources.${s.replace(":", "_")}`) ? t(`sources.${s.replace(":", "_")}`) : s);
  const tc = useTranslations("common");
  const te = useTranslations("contactEvents");
  const tcs = useTranslations("calls");
  const ti = useTranslations("inbox");
  const f = useFormat();
  const locale = useLocale();
  const canEdit = useCan("agent");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data: c, loading, error, reload } = useApi<ContactDetail>(`/contacts/${id}`);
  const stages = useApi<Stage[]>("/pipeline/stages").data ?? [];
  const allTags = useApi<Tag[]>("/tags");
  const [note, setNote] = React.useState("");
  const [busy, setBusy] = React.useState<string | null>(null);
  const [consentOpen, setConsentOpen] = React.useState(false);
  const [newTag, setNewTag] = React.useState("");
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  async function run(key: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(key);
    try {
      await fn();
      if (ok) toast(ok);
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  if (error === "not_found")
    return <EmptyState icon={X} title={t("notFound")} action={<Link href="/leads" className="text-accent underline">{t("back")}</Link>} />;

  if (loading && !c)
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="h-24" />
        <div className="grid gap-4 lg:grid-cols-3">
          <Skeleton className="h-80 lg:col-span-2" />
          <Skeleton className="h-80" />
        </div>
      </div>
    );
  if (!c) return null;

  const stage = stages.find((s) => s.id === c.stage_id);
  const unusedTags = (allTags.data ?? []).filter((x) => !c.tags.some((y) => y.id === x.id));

  return (
    <div className="flex flex-col gap-5">
      <Link href="/leads" className="flex w-fit items-center gap-1.5 text-sm text-muted transition hover:text-fg">
        <Back className="size-4" /> {t("back")}
      </Link>

      {canEdit && !c.phone && (
        <PhoneFix
          raw={c.custom?.phone_raw}
          busy={busy === "phone"}
          onSave={(phone) => {
            const { phone_raw: _drop, ...custom } = c.custom ?? {}; // eslint-disable-line @typescript-eslint/no-unused-vars
            return run("phone", () => api(`/contacts/${c.id}`, { method: "PATCH", body: { phone, custom } }), tc("saved"));
          }}
        />
      )}

      {/* Header */}
      <Card className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:p-6 animate-slide-up">
        <div className="flex size-16 shrink-0 items-center justify-center rounded-full bg-accent-soft text-2xl font-semibold text-accent">
          {(c.full_name || c.email || "?").slice(0, 1)}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{c.full_name || t("noName")}</h1>
            {c.has_consent ? (
              <Badge tone="success">
                <ShieldCheck className="size-3" /> {t("consented")}
              </Badge>
            ) : (
              <Badge tone="warning">{t("noConsent")}</Badge>
            )}
            {c.on_dnc && <Badge tone="danger">{t("dnc")}</Badge>}
          </div>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
            {c.phone && (
              <a href={`tel:${c.phone}`} className="flex items-center gap-1.5 hover:text-fg">
                <PhoneCall className="size-3.5" /> <Phone value={c.phone} />
              </a>
            )}
            {c.email && (
              <a href={`mailto:${c.email}`} className="flex items-center gap-1.5 hover:text-fg" dir="ltr">
                <Mail className="size-3.5" /> {c.email}
              </a>
            )}
            {c.company_name &&
              (c.company_id ? (
                <Link href={`/companies/${c.company_id}`} className="flex items-center gap-1.5 hover:text-fg hover:underline">
                  <Building2 className="size-3.5" /> {c.company_name}
                </Link>
              ) : (
                <span>{c.company_name}</span>
              ))}
            {c.city && <span>{c.city}</span>}
          </div>
        </div>
        {canEdit && (
          <div className="flex gap-2 sm:self-end">
            <EmailButton contact={c} onSent={reload} />
          </div>
        )}
        <div className="flex flex-col gap-1 sm:w-48">
          <label htmlFor="stage" className="text-xs text-subtle">
            {t("stage")}
          </label>
          <Select
            id="stage"
            value={c.stage_id ?? ""}
            disabled={!canEdit || busy === "stage"}
            onChange={(e) => run("stage", () => api(`/contacts/${c.id}`, { method: "PATCH", body: { stage_id: e.target.value || null } }), tc("saved"))}
          >
            {stages.map((s) => (
              <option key={s.id} value={s.id}>
                {stageLabel(s, locale)}
              </option>
            ))}
          </Select>
          {stage && <Badge tone={stageTone(stage)} className="sr-only">{stageLabel(stage, locale)}</Badge>}
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-3 lg:items-start">
        {/* Timeline */}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>{t("timeline")}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            {canEdit && (
              <div className="flex flex-col gap-2">
                <Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("notePlaceholder")} aria-label={t("addNote")} className="min-h-20" maxLength={5000} />
                <Button
                  size="sm"
                  className="self-end"
                  disabled={!note.trim()}
                  loading={busy === "note"}
                  onClick={() => run("note", async () => (await api(`/contacts/${c.id}/notes`, { method: "POST", body: { body: note } }), setNote("")), t("noteAdded"))}
                >
                  {t("addNote")}
                </Button>
              </div>
            )}
            <ol className="relative flex flex-col gap-4 before:absolute before:inset-y-2 before:start-[15px] before:w-px before:bg-border">
              {c.events.map((ev) => {
                const Icon = EVENT_ICON[ev.kind] ?? CircleDot;
                const callId = typeof ev.meta.call_id === "string" ? ev.meta.call_id : null;
                // Phase 3: messages ("<channel>:<direction>") open the inbox, meetings open the calendar.
                const msgChannel = ev.kind === "message" && typeof ev.meta.channel === "string" ? (ev.meta.channel as Channel) : null;
                const href = callId ? `/calls/${callId}` : msgChannel ? `/inbox?c=${c.id}` : ev.kind === "meeting" || ev.kind === "meeting_canceled" ? "/calendar" : null;
                const label = t.has(`events.${ev.kind}`) ? t(`events.${ev.kind}`) : te.has(ev.kind) ? te(ev.kind) : ev.kind;
                // "call" events are titled "<direction>:<status>", call summaries by outcome.
                const [dir, st] = ev.kind === "call" && ev.title?.includes(":") ? ev.title.split(":") : [null, null];
                const msgDir = msgChannel && typeof ev.meta.direction === "string" ? ev.meta.direction : null;
                const msgStatus = msgChannel && typeof ev.meta.status === "string" ? ev.meta.status : null;
                const title = msgChannel
                  ? `${ti(`channel.${msgChannel}`)} · ${msgDir === "in" ? ti("received") : ti.has(`status.${msgStatus}`) ? ti(`status.${msgStatus}`) : (msgStatus ?? "")}`
                  : ev.kind === "call" && dir && st
                    ? `${tcs.has(`direction.${dir}`) ? tcs(`direction.${dir}`) : dir} · ${tcs.has(`status.${st}`) ? tcs(`status.${st}`) : st}`
                    : ev.kind === "call_summary" && ev.title && tcs.has(`outcome.${ev.title}`)
                      ? tcs(`outcome.${ev.title}`)
                      : ev.kind === "created" && ev.title
                        ? sourceLabel(ev.title)
                        : ev.title;
                return (
                  <li key={ev.id} className="relative flex gap-3 animate-fade-in">
                    <div
                      className={cn(
                        "z-10 flex size-8 shrink-0 items-center justify-center rounded-full border",
                        EVENT_TONE[ev.kind] ?? "border-border bg-surface-solid text-muted",
                      )}
                    >
                      {msgChannel ? <ChannelIcon channel={msgChannel} /> : <Icon className="size-4" />}
                    </div>
                    <div className="min-w-0 flex-1 pt-1">
                      <p className="text-sm">
                        {href ? (
                          <Link href={href} className="font-medium hover:underline">
                            {label}
                          </Link>
                        ) : (
                          <span className="font-medium">{label}</span>
                        )}
                        {title && <span className="text-muted"> · {title}</span>}
                      </p>
                      {ev.body && <p dir="auto" className="mt-1 whitespace-pre-wrap rounded-xl bg-surface-muted p-3 text-sm">{ev.body}</p>}
                      <p className="mt-1 text-xs text-subtle" title={f.dateTime(ev.created_at)}>
                        {f.ago(ev.created_at)}
                        {typeof ev.meta.by === "string" && ` · ${ev.meta.by}`}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ol>
          </CardContent>
        </Card>

        <div className="flex flex-col gap-5">
          <ContactCalls contactId={c.id} />
          <ContactFollowUps contactId={c.id} />

          {/* Memory */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Brain className="size-4 text-accent" /> {t("memory")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-sm text-muted">{c.memory?.summary || t("memoryEmpty")}</p>
            </CardContent>
          </Card>

          {/* Tags */}
          <Card>
            <CardHeader>
              <CardTitle>{t("tags")}</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <div className="flex flex-wrap gap-1.5">
                {c.tags.length === 0 && <span className="text-sm text-subtle">{t("noTags")}</span>}
                {c.tags.map((x) => (
                  <Badge key={x.id} tone="accent" className="gap-1 pe-1">
                    {x.name}
                    {canEdit && (
                      <button aria-label={tc("delete")} className="rounded-full p-0.5 hover:bg-accent/20" onClick={() => run("tag", () => api(`/contacts/${c.id}/tags/${x.id}`, { method: "DELETE" }))}>
                        <X className="size-3" />
                      </button>
                    )}
                  </Badge>
                ))}
              </div>
              {canEdit && (
                <form
                  className="flex gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const name = newTag.trim();
                    if (!name) return;
                    run("tag", async () => {
                      const existing = unusedTags.find((x) => x.name === name);
                      const tag = existing ?? (await api<Tag>("/tags", { method: "POST", body: { name } }));
                      await api(`/contacts/${c.id}/tags/${tag.id}`, { method: "PUT" });
                      setNewTag("");
                      allTags.reload();
                    });
                  }}
                >
                  <Input list="tag-options" value={newTag} onChange={(e) => setNewTag(e.target.value)} placeholder={t("addTag")} aria-label={t("addTag")} className="h-9" maxLength={64} />
                  <datalist id="tag-options">
                    {unusedTags.map((x) => (
                      <option key={x.id} value={x.name} />
                    ))}
                  </datalist>
                  <Button size="sm" type="submit" variant="secondary" loading={busy === "tag"} aria-label={t("addTag")}>
                    <Plus />
                  </Button>
                </form>
              )}
            </CardContent>
          </Card>

          {/* Consent & compliance */}
          <Card>
            <CardHeader>
              <CardTitle>{t("compliance")}</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {c.consents.length === 0 ? (
                <p className="text-sm text-muted">{t("noConsentBody")}</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {c.consents.map((x) => (
                    <li key={x.id} className="rounded-xl bg-surface-muted p-3 text-sm">
                      <div className="flex items-center justify-between">
                        <Badge tone={x.status === "granted" ? "success" : "danger"}>{t(`consentStatus.${x.status}`)}</Badge>
                        <span className="text-xs text-subtle">{t(`channels.${x.channel}`)}</span>
                      </div>
                      <p className="mt-2 text-muted">{x.proof}</p>
                      <p className="mt-1 text-xs text-subtle">
                        {f.date(x.created_at)} · {f.hijri(x.created_at)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
              {canEdit && (
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" onClick={() => setConsentOpen(true)}>
                    <ShieldCheck /> {t("recordConsent")}
                  </Button>
                  {c.phone && !c.on_dnc && (
                    <ConfirmButton size="sm" onConfirm={() => run("dnc", () => api("/dnc", { method: "POST", body: { phone: c.phone, reason: "contact page" } }), t("dncAdded"))}>
                      <Ban /> {t("addDnc")}
                    </ConfirmButton>
                  )}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Details */}
          <Card>
            <CardHeader>
              <CardTitle>{t("details")}</CardTitle>
            </CardHeader>
            <CardContent>
              <dl className="flex flex-col gap-2 text-sm">
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{t("source")}</dt>
                  <dd className="truncate">{sourceLabel(c.source)}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{t("created")}</dt>
                  <dd title={f.hijri(c.created_at)}>{f.date(c.created_at)}</dd>
                </div>
                {Object.entries(c.custom ?? {}).filter(([k]) => k !== "phone_raw").map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-3">
                    <dt className="truncate text-muted">{k}</dt>
                    <dd className="truncate">{String(v)}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
          {canAdmin && <ContactPrivacy contactId={c.id} name={c.full_name} />}
        </div>
      </div>

      <Sheet open={consentOpen} onClose={() => setConsentOpen(false)} title={t("recordConsent")} description={t("consentHint")} closeLabel={tc("close")}>
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget);
            run(
              "consent",
              async () => {
                await api(`/contacts/${c.id}/consents`, {
                  method: "POST",
                  body: { channel: fd.get("channel"), status: fd.get("status"), source: fd.get("source"), proof: fd.get("proof") },
                });
                setConsentOpen(false);
              },
              tc("saved"),
            );
          }}
        >
          <Field label={t("channel")} htmlFor="cs-channel">
            <Select id="cs-channel" name="channel" defaultValue="all">
              {["all", "call", "sms", "whatsapp", "email"].map((ch) => (
                <option key={ch} value={ch}>
                  {t(`channels.${ch}`)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("status")} htmlFor="cs-status">
            <Select id="cs-status" name="status" defaultValue="granted">
              <option value="granted">{t("consentStatus.granted")}</option>
              <option value="revoked">{t("consentStatus.revoked")}</option>
            </Select>
          </Field>
          <Field label={t("consentSource")} htmlFor="cs-source">
            <Input id="cs-source" name="source" defaultValue="manual" maxLength={120} />
          </Field>
          <Field label={t("proof")} htmlFor="cs-proof" hint={t("proofHint")}>
            <Textarea id="cs-proof" name="proof" required minLength={3} maxLength={2000} />
          </Field>
          <Button type="submit" loading={busy === "consent"}>
            {tc("save")}
          </Button>
        </form>
      </Sheet>
    </div>
  );
}

/** Lead without a usable number (e.g. imported "without number"): fix it right here. */
function PhoneFix({ raw, busy, onSave }: { raw?: string; busy: boolean; onSave: (phone: string) => Promise<void> }) {
  const t = useTranslations("leadPhoneFix");
  const [value, setValue] = React.useState(raw ?? "");
  return (
    <FixHint tone={raw ? "danger" : "info"} icon={PhoneOff}>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (value.trim()) void onSave(value);
        }}
      >
        <span className="me-1">{raw ? t("invalid", { value: raw }) : t("missing")}</span>
        <div className="w-full sm:w-56">
          <PhoneInput aria-label={t("label")} placeholder="05xxxxxxxx" value={value} onChange={setValue} className="h-8" feedback={false} />
        </div>
        <Button type="submit" size="sm" loading={busy} disabled={!value.trim()}>
          {t("save")}
        </Button>
      </form>
    </FixHint>
  );
}
