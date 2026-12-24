"use client";
import { ArrowLeft, ArrowRight, Ban, Clock, FlaskConical, Inbox, MailOpen, Search, Send, UserCheck, UserRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { usePoll } from "@/components/calls/shared";
import { Avatar, ChannelBadge, ChannelIcon, MessageStatus } from "@/components/phase3/shared";
import { CHANNELS, type Channel, type ChannelStatus, type ConversationPage, type Template, type Thread } from "@/components/phase3/types";
import { useCan, useMe } from "@/components/shell/me-context";
import { Badge, StatusDot } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input, Select, Textarea } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { safeTimeZone } from "@/lib/timezone";
import { useApi } from "@/lib/use-api";
import { isSocialChannel } from "@/lib/social";
import { cn } from "@/lib/utils";

type Filter = "all" | Channel;

function ConversationList({
  selected,
  onSelect,
}: {
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const t = useTranslations("inbox");
  const tfix = useTranslations("fix");
  const f = useFormat();
  const [filter, setFilter] = React.useState<Filter>("all");
  const [unread, setUnread] = React.useState(false);
  const [assignee, setAssignee] = React.useState("");
  const [q, setQ] = React.useState("");
  const [query, setQuery] = React.useState("");
  React.useEffect(() => {
    const id = setTimeout(() => setQuery(q.trim()), 300);
    return () => clearTimeout(id);
  }, [q]);
  const params = new URLSearchParams({ limit: "50" });
  if (filter !== "all") params.set("channel", filter);
  if (unread) params.set("unread", "true");
  if (assignee) params.set("assignee", assignee);
  if (query) params.set("q", query);
  const filtered = Boolean(query || filter !== "all" || unread || assignee);
  const { data, loading, error, reload } = useApi<ConversationPage>(`/inbox/conversations?${params}`);
  usePoll(reload, 5000);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-col gap-2 border-b border-border p-3">
        <div className="relative">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-subtle" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
        </div>
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label={t("filters")}>
          {(["all", ...CHANNELS] as Filter[]).map((v) => {
            const label = v === "all" ? t("all") : t(`channel.${v}`);
            return (
              <button
                key={v}
                onClick={() => setFilter(v)}
                aria-pressed={filter === v}
                aria-label={label}
                data-tip={v === "all" ? undefined : label}
                className={cn(
                  "flex h-8 shrink-0 items-center justify-center gap-1.5 rounded-full text-xs transition",
                  v === "all" ? "px-3" : "w-8",
                  filter === v ? "bg-accent text-accent-fg" : "bg-surface-muted text-muted hover:text-fg",
                )}
              >
                {v === "all" ? label : <ChannelIcon channel={v} className={cn("size-4", filter === v && "text-accent-fg")} />}
              </button>
            );
          })}
          <button
            onClick={() => setUnread((u) => !u)}
            aria-pressed={unread}
            aria-label={t("unreadOnly")}
            data-tip={t("unreadOnly")}
            className={cn(
              "ms-auto flex h-8 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs transition",
              unread ? "bg-accent-soft text-accent" : "text-muted hover:bg-surface-muted hover:text-fg",
            )}
          >
            <MailOpen className="size-4" aria-hidden />
            {data && data.unread_total > 0 && <span className="tabular">{f.number(data.unread_total)}</span>}
          </button>
        </div>
        <Select aria-label={t("assignee")} value={assignee} onChange={(e) => setAssignee(e.target.value)} className="h-8 text-xs">
          <option value="">{t("everyone")}</option>
          <option value="me">{t("mine")}</option>
          <option value="none">{t("unassigned")}</option>
        </Select>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {error && !data ? (
          <p className="p-5 text-sm text-danger">{t("loadError")}</p>
        ) : loading && !data ? (
          <div className="p-4">
            <SkeletonRows rows={6} />
          </div>
        ) : !data?.items.length ? (
          <EmptyState
            icon={filtered ? Search : Inbox}
            title={filtered ? t("noMatch") : t("emptyTitle")}
            description={filtered ? undefined : t("emptyBody")}
            action={
              !filtered && (
                <Link href="/leads" className={buttonVariants({ variant: "secondary", size: "sm" })}>
                  {tfix("openLeads")}
                </Link>
              )
            }
          />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.items.map((c) => (
              <li key={c.contact_id}>
                <button
                  onClick={() => onSelect(c.contact_id)}
                  aria-current={selected === c.contact_id ? "true" : undefined}
                  className={cn(
                    "relative flex w-full items-start gap-3 px-4 py-3 text-start transition hover:bg-surface-muted",
                    selected === c.contact_id && "bg-accent-soft hover:bg-accent-soft",
                  )}
                >
                  {selected === c.contact_id && <span aria-hidden className="absolute inset-y-2 start-0 w-0.5 rounded-full bg-accent" />}
                  <Avatar name={c.name || c.phone || c.email || "?"} />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <p className={cn("truncate text-sm", c.unread ? "font-semibold" : "font-medium")}>
                        {c.name || <Phone value={c.phone ?? c.email} />}
                      </p>
                      {c.last_at && <span className="ms-auto shrink-0 text-[11px] text-subtle">{f.ago(c.last_at)}</span>}
                    </div>
                    {c.last && (
                      <p className={cn("mt-0.5 flex items-center gap-1.5 truncate text-xs", c.unread ? "text-fg" : "text-muted")}>
                        <ChannelIcon channel={c.last.channel} className="size-3.5 shrink-0" />
                        {c.last.direction === "out" && <span className="text-subtle">{t("you")}:</span>}
                        <span className="truncate" dir="auto">
                          {c.last.subject || c.last.body || t(`media.${c.last.media_type ?? "none"}`)}
                        </span>
                      </p>
                    )}
                  </div>
                  {c.unread > 0 && (
                    <span className="mt-1 flex h-5 min-w-5 items-center justify-center rounded-full bg-accent px-1.5 text-[11px] font-semibold tabular text-accent-fg">
                      {f.number(c.unread)}
                    </span>
                  )}
                  {c.opted_out && (
                    <span role="img" aria-label={t("optedOut")} data-tip={t("optedOut")} className="mt-1 text-danger">
                      <Ban className="size-4" />
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

type Member = { id: string; full_name: string; email: string; is_active: boolean };

/** Who looks after this conversation (the contact's owner). Shown as an icon + name, changed in place. */
function AssignSelect({ contactId, value, disabled, onChanged }: { contactId: string; value: string | null; disabled: boolean; onChanged: () => void }) {
  const t = useTranslations("inbox");
  const toast = useToast();
  const errorText = useErrorText();
  const { data: team } = useApi<Member[]>("/users");
  const [busy, setBusy] = React.useState(false);
  const members = (team ?? []).filter((m) => m.is_active || m.id === value);
  const change = async (id: string) => {
    setBusy(true);
    try {
      await api(`/inbox/conversations/${contactId}/assign`, { method: "POST", body: { user_id: id || null } });
      toast(id ? t("assignedTo", { name: members.find((m) => m.id === id)?.full_name || "" }) : t("unassignedDone"));
      onChanged();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="relative flex shrink-0 items-center" title={t("assignee")}>
      <UserCheck className="pointer-events-none absolute start-2.5 size-4 text-subtle" />
      <Select
        aria-label={t("assignee")}
        value={value ?? ""}
        disabled={disabled || busy || !team}
        onChange={(e) => void change(e.target.value)}
        className="h-9 w-auto max-w-[9.5rem] ps-8 text-xs sm:max-w-[12rem]"
      >
        <option value="">{t("unassigned")}</option>
        {members.map((m) => (
          <option key={m.id} value={m.id}>
            {m.full_name || m.email}
          </option>
        ))}
      </Select>
    </div>
  );
}

function Composer({ thread, onSent }: { thread: Thread; onSent: () => void }) {
  const t = useTranslations("inbox");
  const toast = useToast();
  const errorText = useErrorText();
  const c = thread.contact;
  const lastIn = [...thread.messages].reverse().find((m) => m.direction === "in");
  const socialLast = lastIn && isSocialChannel(lastIn.channel) ? lastIn.channel : null;
  const initial: Channel = lastIn && !isSocialChannel(lastIn.channel) ? lastIn.channel : c.phone ? "whatsapp" : "email";
  const [channel, setChannel] = React.useState<Channel>(initial);
  const [body, setBody] = React.useState("");
  const [subject, setSubject] = React.useState("");
  const [templateId, setTemplateId] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const { data: templates } = useApi<Template[]>(`/messaging/templates?channel=${channel}`);
  const usable = (templates ?? []).filter((x) => x.enabled);
  const tpl = usable.find((x) => x.id === templateId);
  const windowClosed = channel === "whatsapp" && !thread.whatsapp_window_open;
  const needsTemplate = windowClosed && !tpl;
  const noAddress = channel === "email" ? !c.email : !c.phone;

  if (c.opted_out) {
    return (
      <div className="flex items-center gap-2 border-t border-border bg-danger-soft/40 px-4 py-3 text-sm text-danger">
        <Ban className="size-4" /> {t("optedOutBody")}
      </div>
    );
  }
  const send = async () => {
    setBusy(true);
    try {
      const m = await api<{ status: string; error: string | null }>(`/inbox/conversations/${c.id}/send`, {
        method: "POST",
        body: { channel, body, subject, template_id: templateId || null },
      });
      if (m.status === "sent" || m.status === "queued") {
        setBody("");
        setSubject("");
        setTemplateId("");
      } else {
        toast(m.error && t.has(`reason.${m.error}`) ? t(`reason.${m.error}`) : t(`status.${m.status}`), "error");
      }
      onSent();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-col gap-2 border-t border-border p-3">
      {socialLast && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl bg-accent-soft/60 px-3 py-2 text-xs">
          <ChannelIcon channel={socialLast} className="size-3.5" />
          <span className="flex-1">{t("socialReplyHint")}</span>
          <Link href="/social" className={buttonVariants({ size: "sm", variant: "secondary" })}>
            {t("openSocial")}
          </Link>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label={t("sendVia")} value={channel} onChange={(e) => (setChannel(e.target.value as Channel), setTemplateId(""))} className="h-9 w-auto">
          {CHANNELS.map((ch) => (
            <option key={ch} value={ch}>
              {t(`channel.${ch}`)}
            </option>
          ))}
        </Select>
        {usable.length > 0 && (
          <Select aria-label={t("template")} value={templateId} onChange={(e) => setTemplateId(e.target.value)} className="h-9 w-auto max-w-[14rem]">
            <option value="">{t("noTemplate")}</option>
            {usable.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </Select>
        )}
        {channel === "whatsapp" && (
          <Badge tone={thread.whatsapp_window_open ? "success" : "warning"} className="gap-1">
            <Clock className="size-3" /> {thread.whatsapp_window_open ? t("windowOpen") : t("windowClosed")}
          </Badge>
        )}
      </div>
      {needsTemplate && <p className="text-xs text-warning">{t("windowHint")}</p>}
      {noAddress && <p className="text-xs text-danger">{channel === "email" ? t("noEmail") : t("noPhone")}</p>}
      {channel === "email" && !tpl && (
        <Input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder={t("subject")} aria-label={t("subject")} maxLength={300} />
      )}
      <div className="flex items-end gap-2">
        <Textarea
          dir="auto"
          value={tpl ? tpl.body : body}
          readOnly={Boolean(tpl)}
          onChange={(e) => setBody(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !busy) void send();
          }}
          placeholder={needsTemplate ? t("pickTemplate") : t("typeMessage")}
          aria-label={t("typeMessage")}
          className="min-h-11 flex-1 resize-none"
          rows={2}
          maxLength={4096}
        />
        <Button onClick={send} loading={busy} disabled={noAddress || needsTemplate || (!tpl && !body.trim())} aria-label={t("send")}>
          <Send className="rtl:-scale-x-100" /> <span className="hidden sm:inline">{t("send")}</span>
        </Button>
      </div>
    </div>
  );
}

function ThreadView({ contactId, onBack }: { contactId: string; onBack: () => void }) {
  const t = useTranslations("inbox");
  const f = useFormat();
  const locale = useLocale();
  const canEdit = useCan("agent");
  const me = useMe();
  const { data, error, loading, reload } = useApi<Thread>(`/inbox/conversations/${contactId}`);
  usePoll(reload, 4000);
  const end = React.useRef<HTMLDivElement>(null);
  const count = data?.messages.length ?? 0;
  const unseen = data?.messages.some((m) => m.direction === "in" && !m.seen_at);
  React.useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [count, contactId]);
  React.useEffect(() => {
    if (unseen && canEdit) void api(`/inbox/conversations/${contactId}/read`, { method: "POST" }).catch(() => undefined);
  }, [unseen, contactId, canEdit]);
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  if (error && !data) return <p className="p-6 text-sm text-danger">{t("loadError")}</p>;
  if (loading && !data) return <div className="p-6"><SkeletonRows rows={5} /></div>;
  if (!data) return null;
  const c = data.contact;
  const dayOf = data.messages.map((m) => f.date(m.created_at));
  const timeFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-SA" : "en-GB", { timeStyle: "short", timeZone: safeTimeZone(me.org.timezone) });
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-3 border-b border-border px-4 py-3">
        <Button variant="ghost" size="icon" className="md:hidden" onClick={onBack} aria-label={t("back")}>
          <Back />
        </Button>
        <Avatar name={c.name || c.phone || "?"} className="size-9" />
        <div className="min-w-0 flex-1">
          <p className="truncate font-semibold">{c.name || <Phone value={c.phone} />}</p>
          <p className="truncate text-xs text-subtle">
            <Phone value={c.phone} /> {c.email && <span className="ms-2">{c.email}</span>}
          </p>
        </div>
        {c.opted_out && <Badge tone="danger">{t("optedOut")}</Badge>}
        <AssignSelect contactId={c.id} value={c.owner_user_id ?? null} disabled={!canEdit} onChanged={reload} />
        <Link href={`/leads/${c.id}`} className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "hidden sm:inline-flex")}>
          <UserRound /> {t("openContact")}
        </Link>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto bg-bg/60 px-3 py-4 sm:px-5">
        {data.messages.length === 0 && <EmptyState icon={Send} title={t("noMessagesTitle")} description={t("noMessagesBody")} />}
        <div className="flex flex-col gap-2">
          {data.messages.map((m, i) => {
            const day = dayOf[i];
            const showDay = i === 0 || day !== dayOf[i - 1];
            const mine = m.direction === "out";
            return (
              <React.Fragment key={m.id}>
                {showDay && <p className="my-2 self-center rounded-full border border-border bg-surface-solid px-3 py-0.5 text-[11px] font-medium text-subtle">{day}</p>}
                <div className={cn("flex max-w-[85%] flex-col gap-1 animate-fade-in sm:max-w-[70%]", mine ? "self-end items-end" : "self-start items-start")}>
                  <div
                    dir="auto"
                    className={cn(
                      "whitespace-pre-wrap rounded-2xl px-3.5 py-2 text-sm leading-relaxed",
                      mine ? "rounded-ee-sm bg-accent text-accent-fg" : "rounded-es-sm border border-border bg-surface-solid text-fg",
                      (m.status === "failed" || m.status === "blocked") && "bg-danger-soft text-danger",
                    )}
                  >
                    {m.subject && <p className="mb-1 font-semibold">{m.subject}</p>}
                    {m.body || <span className="italic opacity-80">{t(`media.${m.media_type ?? "none"}`)}</span>}
                  </div>
                  <div className="flex items-center gap-1.5 px-1 text-[11px] text-subtle">
                    <ChannelIcon channel={m.channel} className="size-3" />
                    <span title={f.dateTime(m.created_at)}>{timeFmt.format(new Date(m.created_at))}</span>
                    {mine && m.sent_by && m.sent_by !== "system" && <span>· {t.has(`by.${m.sent_by}`) ? t(`by.${m.sent_by}`) : m.sent_by}</span>}
                    <MessageStatus m={m} />
                  </div>
                </div>
              </React.Fragment>
            );
          })}
        </div>
        <div ref={end} />
      </div>
      {canEdit ? <Composer key={c.id} thread={data} onSent={reload} /> : <p className="border-t border-border p-3 text-center text-xs text-subtle">{t("viewOnly")}</p>}
    </div>
  );
}

function ChannelLights() {
  const t = useTranslations("inbox");
  const { data } = useApi<ChannelStatus>("/messaging/channels");
  if (!data) return null;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {data.fake && (
        <Badge tone="warning" icon={FlaskConical}>
          {t("fakeMode")}
        </Badge>
      )}
      {CHANNELS.map((ch) => {
        const label = `${t(`channel.${ch}`)} · ${data[ch].ready ? t("ready") : t("notReady")}`;
        return (
          <Link
            key={ch}
            href="/integrations?tab=channels"
            aria-label={label}
            data-tip={label}
            className="flex h-7 items-center gap-2 rounded-full border border-border bg-surface-solid px-2.5 text-xs transition hover:border-border-strong"
          >
            <ChannelIcon channel={ch} className="size-4" />
            <StatusDot status={!data[ch].enabled ? "red" : data[ch].ready ? data[ch].health : "unknown"} />
          </Link>
        );
      })}
    </div>
  );
}

function InboxInner() {
  const t = useTranslations("inbox");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const selected = params.get("c");
  const select = (id: string | null) => router.replace(id ? `${pathname}?c=${id}` : pathname, { scroll: false });
  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} actions={<ChannelLights />} />
      <Card className="grid h-[calc(100dvh-15rem)] min-h-[28rem] overflow-hidden md:grid-cols-[20rem_1fr] xl:grid-cols-[22rem_1fr]">
        <div className={cn("min-h-0 min-w-0 border-border md:border-e", selected ? "hidden md:block" : "block")}>
          <ConversationList selected={selected} onSelect={select} />
        </div>
        <div className={cn("min-h-0 min-w-0", selected ? "block" : "hidden md:block")}>
          {selected ? (
            <ThreadView key={selected} contactId={selected} onBack={() => select(null)} />
          ) : (
            <div className="flex h-full items-center justify-center">
              <EmptyState icon={Inbox} title={t("pickTitle")} description={t("pickBody")} />
            </div>
          )}
        </div>
      </Card>
      <p className="mt-3 flex flex-wrap items-center gap-2 text-xs text-subtle">
        <ChannelBadge channel="whatsapp" /> {t("footer")}
      </p>
    </>
  );
}

export default function InboxPage() {
  return (
    <React.Suspense>
      <InboxInner />
    </React.Suspense>
  );
}
