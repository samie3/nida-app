"use client";
import { AudioLines, BookOpenText, Keyboard, Mic, MicOff, PhoneCall, PhoneOff, RotateCcw, Send, Sparkles, TriangleAlert, Zap } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { VoiceSession, type SessionStatus, type VoiceEvent } from "@/lib/voice-session";

type Msg = { role: "user" | "assistant"; content: string; meta?: { provider?: string; latency_ms?: number; fallback?: boolean; knowledge?: string[]; end?: boolean } };
type ChatOut = { reply: string; end_call: boolean; provider: string; fallback_used: boolean; latency_ms: number; knowledge: { title: string }[] };

function Bubble({ m }: { m: Msg }) {
  const t = useTranslations("agents.test");
  const f = useFormat();
  const mine = m.role === "user";
  return (
    <div className={cn("flex flex-col gap-1 animate-fade-in", mine ? "items-end" : "items-start")}>
      <div
        dir="auto"
        className={cn(
          "max-w-[85%] whitespace-pre-wrap rounded-3xl px-4 py-2.5 text-sm leading-relaxed shadow-sm",
          mine ? "rounded-ee-md bg-accent text-accent-fg" : "rounded-es-md bg-surface-solid text-fg ring-1 ring-[var(--border)]",
        )}
      >
        {m.content}
      </div>
      {m.meta && (
        <div className="flex flex-wrap items-center gap-1 px-1 text-[11px] text-subtle">
          {m.meta.provider && <span>{m.meta.provider}</span>}
          {m.meta.latency_ms !== undefined && <span>· {f.number(m.meta.latency_ms)} ms</span>}
          {m.meta.fallback && (
            <Badge tone="warning" className="px-1.5 py-0 text-[10px]">
              {t("fallback")}
            </Badge>
          )}
          {m.meta.knowledge?.map((k) => (
            <Badge key={k} tone="accent" className="px-1.5 py-0 text-[10px]">
              <BookOpenText className="size-3" /> {k}
            </Badge>
          ))}
          {m.meta.end && <Badge className="px-1.5 py-0 text-[10px]">{t("callEnded")}</Badge>}
        </div>
      )}
    </div>
  );
}

function useAutoscroll(dep: unknown) {
  const ref = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    ref.current?.scrollTo({ top: ref.current.scrollHeight, behavior: "smooth" });
  }, [dep]);
  return ref;
}

// ---------------------------------------------------------------- text
function TextChat({ agentId, version, dirty }: { agentId: string; version: number; dirty: boolean }) {
  const t = useTranslations("agents.test");
  // The greeting exactly as callers hear it (placeholders filled from the business profile).
  const compiled = useApi<{ greeting: string }>(`/agents/${agentId}/prompt?v=${version}`);
  const greeting = compiled.data?.greeting ?? "";
  const toast = useToast();
  const errorText = useErrorText();
  const [msgs, setMsgs] = React.useState<Msg[]>([]);
  const [text, setText] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const ref = useAutoscroll(msgs.length + (busy ? 1 : 0));

  async function send(e?: React.FormEvent) {
    e?.preventDefault();
    const content = text.trim();
    if (!content || busy) return;
    const history: Msg[] = [...(msgs.length ? msgs : greeting ? [{ role: "assistant" as const, content: greeting }] : []), { role: "user", content }];
    setMsgs(history);
    setText("");
    setBusy(true);
    try {
      const r = await api<ChatOut>(`/agents/${agentId}/chat`, { method: "POST", body: { messages: history.slice(-40).map(({ role, content }) => ({ role, content })) } });
      setMsgs([
        ...history,
        { role: "assistant", content: r.reply, meta: { provider: r.provider, latency_ms: r.latency_ms, fallback: r.fallback_used, knowledge: r.knowledge.map((k) => k.title), end: r.end_call } },
      ]);
    } catch (err) {
      toast(errorText(err), "error");
      setMsgs(history.slice(0, -1));
      setText(content);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex h-[min(560px,70dvh)] flex-col">
      {dirty && <p className="mx-4 mt-3 rounded-xl bg-warning-soft px-3 py-2 text-xs text-warning">{t("unsavedNote")}</p>}
      <div ref={ref} className="flex flex-1 flex-col gap-3 overflow-y-auto p-4">
        {msgs.length === 0 ? (
          <>
            <EmptyState icon={Keyboard} title={t("textEmptyTitle")} description={t("textEmptyBody")} className="my-auto" />
            {greeting && <Bubble m={{ role: "assistant", content: greeting }} />}
          </>
        ) : (
          msgs.map((m, i) => <Bubble key={i} m={m} />)
        )}
        {busy && (
          <div className="flex items-center gap-1.5 self-start rounded-3xl bg-surface-solid px-4 py-3 ring-1 ring-[var(--border)]" aria-label={t("thinking")}>
            {[0, 1, 2].map((i) => (
              <span key={i} className="size-1.5 animate-bounce rounded-full bg-subtle" style={{ animationDelay: `${i * 120}ms` }} />
            ))}
          </div>
        )}
      </div>
      <form onSubmit={send} className="flex items-center gap-2 border-t border-border p-3">
        {msgs.length > 0 && (
          <Button type="button" variant="ghost" size="icon" aria-label={t("reset")} title={t("reset")} onClick={() => setMsgs([])}>
            <RotateCcw />
          </Button>
        )}
        <Input dir="auto" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("placeholder")} maxLength={2000} aria-label={t("placeholder")} className="h-11 rounded-full px-4" />
        <Button type="submit" size="icon" className="size-11 shrink-0 rounded-full" loading={busy} disabled={!text.trim()} aria-label={t("send")}>
          {!busy && <Send className="rtl:-scale-x-100" />}
        </Button>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------- voice
type Line = { role: "user" | "assistant" | "system"; text: string };

function VoiceTalk({ agentId, dirty }: { agentId: string; dirty: boolean }) {
  const t = useTranslations("agents.test");
  const errorText = useErrorText();
  const [status, setStatus] = React.useState<SessionStatus>("idle");
  const [problem, setProblem] = React.useState<string | null>(null);
  const [lines, setLines] = React.useState<Line[]>([]);
  const [state, setState] = React.useState("");
  const [mode, setMode] = React.useState<{ mode: string; provider?: string } | null>(null);
  const [muted, setMuted] = React.useState(false);
  const [levels, setLevels] = React.useState({ mic: 0, bot: 0 });
  const [noKeys, setNoKeys] = React.useState(false);
  const session = React.useRef<VoiceSession | null>(null);
  const ref = useAutoscroll(lines.length);

  React.useEffect(() => () => session.current?.teardown(), []);

  const onEvent = React.useCallback(
    (e: VoiceEvent) => {
      if (e.type === "transcript" && typeof e.text === "string") setLines((l) => [...l, { role: e.role === "user" ? "user" : "assistant", text: e.text as string }]);
      else if (e.type === "state" && typeof e.state === "string") setState(e.state);
      else if (e.type === "mode") {
        setMode({ mode: String(e.mode), provider: e.provider as string | undefined });
        if (e.reason === "realtime_dropped") setLines((l) => [...l, { role: "system", text: t("switchedToPipeline") }]);
      } else if (e.type === "fallback") setLines((l) => [...l, { role: "system", text: t("usingBackup", { provider: String(e.provider) }) }]);
      else if (e.type === "interrupted") setLines((l) => [...l, { role: "system", text: t("interrupted") }]);
      else if (e.type === "error") setLines((l) => [...l, { role: "system", text: t.has(`errors.${e.code}`) ? t(`errors.${e.code}`) : t("errors.generic") }]);
    },
    [t],
  );

  async function start() {
    setProblem(null);
    setLines([]);
    setMode(null);
    setState("");
    try {
      const r = await api<{ ws_url: string; ticket: string; has_keys: boolean }>(`/agents/${agentId}/talk`, { method: "POST", body: {} });
      setNoKeys(!r.has_keys);
      const s = new VoiceSession({
        onEvent,
        onStatus: (st, detail) => {
          setStatus(st);
          if (detail) setProblem(detail);
        },
        onLevel: (mic, bot) => setLevels({ mic, bot }),
      });
      session.current = s;
      await s.start(r.ws_url, r.ticket);
    } catch (err) {
      setStatus("error");
      setProblem(errorText(err));
    }
  }

  function stop() {
    session.current?.hangUp();
    setStatus("ended");
  }

  const live = status === "live" || status === "connecting";
  const ringScale = 1 + Math.min(0.35, Math.max(levels.mic, levels.bot) * 0.6);
  const speaking = levels.bot > levels.mic;

  return (
    <div className="flex h-[min(560px,70dvh)] flex-col">
      {dirty && <p className="mx-4 mt-3 rounded-xl bg-warning-soft px-3 py-2 text-xs text-warning">{t("unsavedNote")}</p>}
      <div className="flex flex-col items-center gap-3 px-4 pb-2 pt-6">
        <div className="relative flex size-32 items-center justify-center">
          <span
            className={cn("absolute inset-0 rounded-full transition-transform duration-100", live ? (speaking ? "bg-accent/25" : "bg-success/25") : "bg-surface-muted")}
            style={{ transform: `scale(${live ? ringScale : 1})` }}
          />
          <button
            type="button"
            onClick={live ? stop : start}
            aria-label={live ? t("hangUp") : t("startCall")}
            className={cn(
              "relative flex size-24 items-center justify-center rounded-full text-white shadow-lg transition-all active:scale-95",
              live ? "bg-danger hover:opacity-90" : "bg-gradient-to-br from-accent to-accent-hover hover:shadow-xl",
            )}
          >
            {status === "connecting" ? <AudioLines className="size-9 animate-pulse" /> : live ? <PhoneOff className="size-9" /> : <PhoneCall className="size-9" />}
          </button>
        </div>
        <div className="flex min-h-6 flex-wrap items-center justify-center gap-1.5 text-sm">
          {status === "idle" && <span className="text-muted">{t("tapToTalk")}</span>}
          {status === "connecting" && <span className="text-muted">{t("connecting")}</span>}
          {status === "live" && <span className="font-medium">{t(`states.${state || "connecting"}`)}</span>}
          {status === "ended" && <span className="text-muted">{t("ended")}</span>}
          {mode && (
            <Badge tone={mode.mode === "realtime" ? "accent" : "neutral"}>
              {mode.mode === "realtime" ? <Zap className="size-3" /> : <Sparkles className="size-3" />}
              {t(`modes.${mode.mode}`)}
              {mode.provider ? ` · ${mode.provider}` : ""}
            </Badge>
          )}
        </div>
        {live && (
          <Button size="sm" variant={muted ? "danger-soft" : "secondary"} onClick={() => (session.current?.setMuted(!muted), setMuted(!muted))}>
            {muted ? <MicOff /> : <Mic />} {muted ? t("unmute") : t("mute")}
          </Button>
        )}
      </div>

      {problem && status === "error" && (
        <div className="mx-4 flex items-start gap-2 rounded-2xl bg-danger-soft p-3 text-sm text-danger" role="alert">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          <span>{t.has(`errors.${problem}`) ? t(`errors.${problem}`) : problem}</span>
        </div>
      )}
      {noKeys && (
        <p className="mx-4 mt-2 rounded-xl bg-warning-soft px-3 py-2 text-xs text-warning">
          {t("noKeys")}{" "}
          <Link href="/integrations" className="font-medium underline">
            {t("addKeys")}
          </Link>
        </p>
      )}

      <div ref={ref} className="mt-2 flex flex-1 flex-col gap-2 overflow-y-auto border-t border-border p-4">
        {lines.length === 0 ? (
          <p className="m-auto max-w-xs text-center text-xs leading-relaxed text-subtle">{t("voiceHint")}</p>
        ) : (
          lines.map((l, i) =>
            l.role === "system" ? (
              <p key={i} className="self-center rounded-full bg-surface-muted px-3 py-1 text-[11px] text-subtle animate-fade-in">
                {l.text}
              </p>
            ) : (
              <Bubble key={i} m={{ role: l.role, content: l.text }} />
            ),
          )
        )}
      </div>
    </div>
  );
}

export function TestPanel({ agentId, version, dirty }: { agentId: string; version: number; dirty: boolean }) {
  const t = useTranslations("agents.test");
  const [tab, setTab] = React.useState<"voice" | "text">("voice");
  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-border p-3 ps-5">
        <p className="font-semibold">{t("title")}</p>
        <Tabs
          label={t("title")}
          value={tab}
          onChange={setTab}
          items={[
            { value: "voice", label: t("voice"), icon: Mic },
            { value: "text", label: t("text"), icon: Keyboard },
          ]}
        />
      </div>
      {tab === "voice" ? <VoiceTalk agentId={agentId} dirty={dirty} /> : <TextChat agentId={agentId} version={version} dirty={dirty} />}
    </Card>
  );
}
