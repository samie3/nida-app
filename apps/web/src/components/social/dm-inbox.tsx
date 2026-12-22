"use client";
import { ArrowLeft, ArrowRight, Ban, Bot, Inbox, Search, Send, Sparkles } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { usePoll } from "@/components/calls/shared";
import { Avatar } from "@/components/phase3/shared";
import { useCan } from "@/components/shell/me-context";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input, Select, Textarea } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { ALL_PLATFORMS, type AnyPlatform, type SocialAccount, type SocialConversation, type SocialThread } from "@/lib/social";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { PlatformIcon, PlatformMark } from "./platform-icon";

type Filter = "all" | AnyPlatform;

export function DmInbox({ accounts, onConnect }: { accounts: SocialAccount[]; onConnect: () => void }) {
  const [selected, setSelected] = React.useState<string | null>(null);
  return (
    <Card className="grid h-[calc(100dvh-16rem)] min-h-[28rem] overflow-hidden p-0 md:grid-cols-[20rem_1fr]">
      <div className={cn("min-h-0 border-border md:border-e", selected && "hidden md:block")}>
        <ConversationList selected={selected} onSelect={setSelected} onConnect={onConnect} />
      </div>
      <div className={cn("min-h-0", !selected && "hidden md:block")}>
        {selected ? (
          <ThreadView key={selected} contactId={selected} accounts={accounts} onBack={() => setSelected(null)} />
        ) : (
          <PickHint />
        )}
      </div>
    </Card>
  );
}

function PickHint() {
  const t = useTranslations("social.inbox");
  return <EmptyState icon={Inbox} title={t("pickTitle")} description={t("pickBody")} className="h-full" />;
}

function ConversationList({
  selected,
  onSelect,
  onConnect,
}: {
  selected: string | null;
  onSelect: (id: string) => void;
  onConnect: () => void;
}) {
  const t = useTranslations("social.inbox");
  const tp = useTranslations("social.platform");
  const f = useFormat();
  const [filter, setFilter] = React.useState<Filter>("all");
  const [q, setQ] = React.useState("");
  const [query, setQuery] = React.useState("");
  React.useEffect(() => {
    const id = setTimeout(() => setQuery(q.trim()), 300);
    return () => clearTimeout(id);
  }, [q]);
  const params = new URLSearchParams({ limit: "50" });
  if (filter !== "all") params.set("platform", filter);
  if (query) params.set("q", query);
  const filtered = Boolean(query || filter !== "all");
  const { data, loading, error, reload } = useApi<{ items: SocialConversation[] }>(`/social/conversations?${params}`);
  usePoll(reload, 8000);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-col gap-2 border-b border-border p-3">
        <div className="relative">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-subtle" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
        </div>
        <div className="flex flex-wrap items-center gap-1" role="group">
          {(["all", ...ALL_PLATFORMS] as Filter[]).map((v) => {
            const label = v === "all" ? t("all") : tp(v);
            return (
              <button
                key={v}
                onClick={() => setFilter(v)}
                aria-pressed={filter === v}
                aria-label={label}
                data-tip={v === "all" ? undefined : label}
                className={cn(
                  "flex h-8 shrink-0 items-center justify-center rounded-full text-xs transition",
                  v === "all" ? "px-3" : "w-8",
                  filter === v ? "bg-accent text-accent-fg" : "bg-surface-muted text-muted hover:text-fg",
                )}
              >
                {v === "all" ? label : <PlatformIcon platform={v} className={cn(filter === v && "text-accent-fg")} />}
              </button>
            );
          })}
        </div>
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
                <Button size="sm" variant="secondary" onClick={onConnect}>
                  {t("emptyAction")}
                </Button>
              )
            }
          />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.items.map((c) => (
              <li key={c.contact_id}>
                <button
                  onClick={() => onSelect(c.contact_id)}
                  className={cn(
                    "flex w-full items-start gap-3 px-4 py-3 text-start transition hover:bg-surface-muted",
                    selected === c.contact_id && "bg-accent-soft/60",
                  )}
                >
                  <div className="relative">
                    <Avatar name={c.name || "?"} />
                    {c.channel && (
                      <span className="absolute -bottom-1 -end-1 flex size-5 items-center justify-center rounded-full bg-surface-solid shadow-sm">
                        <PlatformIcon platform={c.channel} className="size-3" />
                      </span>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <p className={cn("truncate text-sm", c.unread ? "font-semibold" : "font-medium")} dir="auto">
                        {c.name || c.phone || "—"}
                      </p>
                      {c.last_at && <span className="ms-auto shrink-0 text-[11px] text-subtle">{f.ago(c.last_at)}</span>}
                    </div>
                    <p className="truncate text-xs text-muted" dir="auto">
                      {c.last_body}
                    </p>
                  </div>
                  {c.unread > 0 && (
                    <span className="mt-1 rounded-full bg-accent px-1.5 text-[11px] tabular text-accent-fg">{f.number(c.unread)}</span>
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

function ThreadView({ contactId, accounts, onBack }: { contactId: string; accounts: SocialAccount[]; onBack: () => void }) {
  const t = useTranslations("social.inbox");
  const tp = useTranslations("social.platform");
  const locale = useLocale();
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const canReply = useCan("agent");
  const { data, reload } = useApi<SocialThread>(`/social/conversations/${contactId}`);
  usePoll(reload, 8000);
  const [platform, setPlatform] = React.useState<AnyPlatform | null>(null);
  const [body, setBody] = React.useState("");
  const [busy, setBusy] = React.useState<"send" | "suggest" | null>(null);
  const endRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    api(`/social/conversations/${contactId}/read`, { method: "POST" }).catch(() => undefined);
  }, [contactId]);
  React.useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [data?.messages.length]);

  if (!data) return <div className="p-5"><SkeletonRows rows={5} /></div>;
  const lastIn = [...data.messages].reverse().find((m) => m.direction === "in");
  const via: AnyPlatform = platform ?? lastIn?.channel ?? data.channels[0] ?? "instagram";
  const canDm = accounts.find((a) => a.platform === via)?.capabilities.dm ?? false;
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  const run = async (kind: "send" | "suggest") => {
    setBusy(kind);
    try {
      if (kind === "suggest") {
        const r = await api<{ reply: string }>(`/social/conversations/${contactId}/suggest`, { method: "POST", body: { platform: via } });
        setBody(r.reply);
        toast(t("suggested"));
      } else {
        await api(`/social/conversations/${contactId}/reply`, { method: "POST", body: { platform: via, body } });
        setBody("");
        toast(t("sent"));
        reload();
      }
    } catch (e) {
      toast(errorText(e), "error");
      if (kind === "send") reload();
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-3 border-b border-border px-4 py-3">
        <Button variant="ghost" size="icon" className="md:hidden" onClick={onBack} aria-label={t("back")}>
          <Back />
        </Button>
        <Avatar name={data.contact.name || "?"} className="size-9" />
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium" dir="auto">{data.contact.name || data.contact.phone}</p>
          <div className="flex flex-wrap gap-2">
            {data.channels.map((c) => (
              <span key={c} className="inline-flex items-center gap-1 text-xs text-muted">
                <PlatformIcon platform={c} className="size-3" />
                <span dir="ltr">{data.handles[c] ? `@${data.handles[c]}` : tp(c)}</span>
              </span>
            ))}
          </div>
        </div>
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-4">
        {data.messages.map((m) => (
          <div key={m.id} className={cn("flex", m.direction === "out" ? "justify-end" : "justify-start")}>
            <div
              className={cn(
                "max-w-[80%] rounded-2xl px-3.5 py-2 text-sm shadow-sm",
                m.direction === "out" ? "bg-accent text-accent-fg" : "bg-surface-muted",
              )}
            >
              <p className="whitespace-pre-wrap break-words" dir="auto">{m.body}</p>
              <p className={cn("mt-1 flex items-center gap-1 text-[11px]", m.direction === "out" ? "text-accent-fg/80" : "text-subtle")}>
                <PlatformIcon platform={m.channel} className={cn("size-3", m.direction === "out" && "text-accent-fg")} />
                {m.sent_by === "auto" && <Bot className="size-3" aria-label={t("auto")} />}
                {f.ago(m.created_at)}
                {m.status === "failed" && m.error && <span className="text-danger">· {errorText(new ApiError(409, `social_${m.error}`))}</span>}
              </p>
            </div>
          </div>
        ))}
        <div ref={endRef} />
      </div>
      {data.contact.opted_out ? (
        <p className="flex items-center gap-2 border-t border-border p-4 text-sm text-muted">
          <Ban className="size-4" aria-hidden />
          {t("optedOut")}
        </p>
      ) : canReply ? (
        <form
          className="flex flex-col gap-2 border-t border-border p-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (body.trim()) run("send");
          }}
        >
          <div className="flex items-center gap-2">
            <Select
              aria-label={t("replyVia")}
              value={via}
              onChange={(e) => setPlatform(e.target.value as AnyPlatform)}
              className="h-9 w-auto"
            >
              {(data.channels.length ? data.channels : [via]).map((c) => (
                <option key={c} value={c}>
                  {tp(c)}
                </option>
              ))}
            </Select>
            <PlatformMark platform={via} />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="ms-auto"
              loading={busy === "suggest"}
              disabled={!lastIn || !canDm}
              data-tip={t("suggestTip")}
              onClick={() => run("suggest")}
            >
              <Sparkles />
              {t("suggest")}
            </Button>
          </div>
          {!canDm ? (
            <p className="text-xs text-muted">{t("noDmHere")}</p>
          ) : (
            <div className="flex items-end gap-2">
              <Textarea
                value={body}
                onChange={(e) => setBody(e.target.value)}
                placeholder={t("typeReply")}
                aria-label={t("typeReply")}
                rows={2}
                maxLength={2000}
                dir="auto"
                className="min-h-[2.75rem] flex-1"
              />
              <Button type="submit" size="icon" loading={busy === "send"} disabled={!body.trim()} aria-label={t("send")} data-tip={t("send")}>
                <Send className="rtl:-scale-x-100" />
              </Button>
            </div>
          )}
        </form>
      ) : null}
    </div>
  );
}
