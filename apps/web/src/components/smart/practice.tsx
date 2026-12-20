"use client";
import { Bot, Dumbbell, Flag, Moon, Plus, SendHorizontal, Sparkles, Trash2, UserRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { FixHint } from "@/components/ui/fix-hint";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Select, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { Bar, LoadError } from "./shared";
import type { AgentLite, Persona, Sparring } from "./types";

type Who = "human" | "auto";
const SCORE_KEYS = ["opening", "discovery", "objection_handling", "closing", "compliance", "tone"] as const;

function scoreTone(n: number) {
  return n >= 75 ? "success" : n >= 50 ? "warning" : "danger";
}

/** Circular score (0–100). */
function ScoreRing({ value, label }: { value: number; label: string }) {
  const f = useFormat();
  const r = 42;
  const c = 2 * Math.PI * r;
  const tone = scoreTone(value);
  return (
    <div className="relative size-28 shrink-0" role="img" aria-label={`${label}: ${value}/100`}>
      <svg viewBox="0 0 100 100" className="size-full -rotate-90">
        <circle cx="50" cy="50" r={r} fill="none" strokeWidth="9" className="stroke-surface-muted" />
        <circle
          cx="50"
          cy="50"
          r={r}
          fill="none"
          strokeWidth="9"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - Math.max(0, Math.min(100, value)) / 100)}
          className={cn(
            "transition-all duration-700",
            tone === "success" && "stroke-success",
            tone === "warning" && "stroke-warning",
            tone === "danger" && "stroke-danger",
          )}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-2xl font-semibold tabular tracking-tight">{f.number(value)}</span>
        <span className="text-[11px] text-muted">{label}</span>
      </div>
    </div>
  );
}

function Difficulty({ n }: { n: number }) {
  return (
    <span className="flex gap-0.5" aria-hidden>
      {[1, 2, 3].map((i) => (
        <span key={i} className={cn("h-1.5 w-3 rounded-full", i <= n ? "bg-accent" : "bg-surface-muted")} />
      ))}
    </span>
  );
}

function Transcript({ s, thinking }: { s: Sparring; thinking: boolean }) {
  const t = useTranslations("smart.practice");
  const end = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [s.transcript.length, thinking]);
  const agentLabel = s.mode === "auto" ? t("aiAgent") : t("you");
  return (
    <div className="flex max-h-[28rem] min-h-48 flex-col gap-3 overflow-y-auto rounded-2xl bg-surface-muted p-3 sm:p-4" aria-live="polite">
      {s.transcript.map((turn, i) => {
        const mine = turn.role === "agent";
        return (
          <div key={i} className={cn("flex flex-col gap-1 animate-fade-in", mine ? "items-end" : "items-start")}>
            <span className="px-1 text-[11px] text-subtle">{mine ? agentLabel : t("customer")}</span>
            <p
              dir="auto"
              className={cn(
                "max-w-[85%] whitespace-pre-wrap rounded-2xl px-3.5 py-2 text-sm leading-relaxed",
                mine ? "rounded-ee-md bg-accent text-white" : "rounded-es-md bg-surface-solid shadow-sm",
              )}
            >
              {turn.text}
            </p>
          </div>
        );
      })}
      {thinking && (
        <div className="flex items-center gap-2 px-1 text-xs text-muted">
          <span className="flex gap-1">
            {[0, 1, 2].map((i) => (
              <span key={i} className="size-1.5 animate-bounce rounded-full bg-subtle" style={{ animationDelay: `${i * 120}ms` }} />
            ))}
          </span>
          {t("thinking")}
        </div>
      )}
      <div ref={end} />
    </div>
  );
}

function Result({ s }: { s: Sparring }) {
  const t = useTranslations("smart.practice");
  const f = useFormat();
  if (s.status === "failed")
    return <p className="rounded-xl bg-danger-soft px-3 py-2 text-sm text-danger">{t("failed", { error: s.error ?? "" })}</p>;
  if (s.status !== "scored" || s.score === null) return null;
  const keys = SCORE_KEYS.filter((k) => typeof s.scores[k] === "number");
  return (
    <div className="flex flex-col gap-5 animate-slide-up">
      <div className="flex flex-col items-center gap-5 sm:flex-row sm:items-start">
        <ScoreRing value={s.score} label={t("score")} />
        <div className="grid w-full flex-1 gap-3 sm:grid-cols-2">
          {keys.map((k) => (
            <div key={k} className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="text-muted">{t(`scores.${k}`)}</span>
                <span className="font-medium tabular">
                  {f.number(s.scores[k])}
                  <span className="text-subtle">/{f.number(10)}</span>
                </span>
              </div>
              <Bar value={s.scores[k] / 10} tone={scoreTone(s.scores[k] * 10)} />
            </div>
          ))}
        </div>
      </div>
      {s.feedback.summary && <p className="text-sm leading-relaxed" dir="auto">{s.feedback.summary}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        {!!s.feedback.strengths?.length && (
          <div className="rounded-2xl bg-success-soft p-4">
            <p className="mb-2 text-sm font-semibold text-success">{t("strengths")}</p>
            <ul className="flex list-disc flex-col gap-1 ps-5 text-sm" dir="auto">
              {s.feedback.strengths.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </div>
        )}
        {!!s.feedback.improvements?.length && (
          <div className="rounded-2xl bg-warning-soft p-4">
            <p className="mb-2 text-sm font-semibold text-warning">{t("improvements")}</p>
            <ul className="flex list-disc flex-col gap-1 ps-5 text-sm" dir="auto">
              {s.feedback.improvements.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}

function NewPractice({ onStarted }: { onStarted: (s: Sparring) => void }) {
  const t = useTranslations("smart.practice");
  const tfix = useTranslations("fix");
  const locale = useLocale();
  const toast = useToast();
  const errText = useErrorText();
  const [who, setWho] = React.useState<Who>("human");
  const [lang, setLang] = React.useState<"ar" | "en">(locale === "en" ? "en" : "ar");
  const [persona, setPersona] = React.useState("busy_manager");
  const [pickedAgent, setAgentId] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const personas = useApi<Persona[]>(`/smart/sparring/personas?lang=${lang}`);
  const agents = useApi<AgentLite[]>("/agents");
  const agentId = pickedAgent || agents.data?.[0]?.id || "";

  const start = async () => {
    setBusy(true);
    try {
      const s = await api<Sparring>("/smart/sparring", {
        method: "POST",
        body: { mode: who, persona, language: lang, agent_id: who === "auto" ? agentId : null },
      });
      onStarted(s);
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("who")} htmlFor="sp-who">
          <div id="sp-who" role="radiogroup" className="grid grid-cols-2 gap-1 rounded-xl bg-surface-muted p-1">
            {(["human", "auto"] as Who[]).map((w) => (
              <button
                key={w}
                role="radio"
                aria-checked={who === w}
                onClick={() => setWho(w)}
                className={cn(
                  "flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm transition-all",
                  who === w ? "bg-surface-solid font-medium shadow-sm" : "text-muted hover:text-fg",
                )}
              >
                {w === "human" ? <UserRound className="size-4" aria-hidden /> : <Bot className="size-4" aria-hidden />}
                <span className="truncate">{w === "human" ? t("me") : t("agent")}</span>
              </button>
            ))}
          </div>
        </Field>
        <Field label={t("language")} htmlFor="sp-lang">
          <Select id="sp-lang" value={lang} onChange={(e) => setLang(e.target.value as "ar" | "en")}>
            <option value="ar">العربية</option>
            <option value="en">English</option>
          </Select>
        </Field>
      </div>
      {who === "auto" && (
        <Field label={t("chooseAgent")} htmlFor="sp-agent">
          {agents.data && agents.data.length === 0 ? (
            <FixHint href="/agent-studio?open=new" action={tfix("createAgent")} compact>
              {t("noAgents")}
            </FixHint>
          ) : (
            <Select id="sp-agent" value={agentId} onChange={(e) => setAgentId(e.target.value)}>
              {(agents.data ?? []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
      )}
      <div className="flex flex-col gap-2">
        <p className="text-sm font-medium">{t("persona")}</p>
        {!personas.data ? (
          <div className="grid gap-2 sm:grid-cols-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-20 rounded-2xl" />
            ))}
          </div>
        ) : (
          <div role="radiogroup" aria-label={t("persona")} className="grid gap-2 sm:grid-cols-2">
            {personas.data.map((p) => (
              <button
                key={p.key}
                role="radio"
                aria-checked={persona === p.key}
                onClick={() => setPersona(p.key)}
                className={cn(
                  "flex flex-col gap-1.5 rounded-2xl border p-3 text-start transition-all",
                  persona === p.key ? "border-accent bg-accent-soft/60 ring-2 ring-accent/20" : "border-border hover:bg-surface-muted",
                )}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium">{p.name}</span>
                  <span className="flex items-center gap-1.5 text-[11px] text-subtle">
                    <Difficulty n={p.difficulty} />
                    <span className="sr-only">{t("difficulty", { n: p.difficulty })}</span>
                  </span>
                </span>
                <span className="line-clamp-2 text-xs text-muted" dir="auto">
                  {p.brief}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={start} loading={busy} disabled={who === "auto" && !agentId}>
          <Dumbbell aria-hidden /> {t("start")}
        </Button>
        {busy && <span className="text-sm text-muted">{who === "auto" ? t("autoRunning") : t("starting")}</span>}
      </div>
    </div>
  );
}

function ActiveSession({ s, onChange }: { s: Sparring; onChange: (s: Sparring) => void }) {
  const t = useTranslations("smart.practice");
  const toast = useToast();
  const errText = useErrorText();
  const canEdit = useCan("agent");
  const [text, setText] = React.useState("");
  const [thinking, setThinking] = React.useState(false);
  const [finishing, setFinishing] = React.useState(false);
  const [ended, setEnded] = React.useState(false);
  const running = s.status === "running" && s.mode === "human";
  const answered = s.transcript.some((x) => x.role === "agent");

  const send = async () => {
    const said = text.trim();
    if (!said || thinking) return;
    setText("");
    setThinking(true);
    onChange({ ...s, transcript: [...s.transcript, { role: "agent", text: said }] });
    try {
      const next = await api<Sparring & { customer_ended: boolean }>(`/smart/sparring/${s.id}/say`, { method: "POST", body: { text: said } });
      onChange(next);
      if (next.customer_ended) setEnded(true);
    } catch (e) {
      onChange(s);
      setText(said);
      toast(errText(e), "error");
    } finally {
      setThinking(false);
    }
  };
  const finish = async () => {
    setFinishing(true);
    try {
      onChange(await api<Sparring>(`/smart/sparring/${s.id}/finish`, { method: "POST" }));
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setFinishing(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="accent">{s.persona.name}</Badge>
        <Difficulty n={s.persona.difficulty} />
        <Badge tone={s.status === "scored" ? "success" : s.status === "failed" ? "danger" : "neutral"} className="ms-auto">
          {t(`status.${s.status}`)}
        </Badge>
      </div>
      {s.persona.brief && (
        <p className="text-xs text-muted" dir="auto">
          {s.persona.brief}
        </p>
      )}
      <Transcript s={s} thinking={thinking} />
      {running && canEdit && (
        <div className="flex flex-col gap-3">
          {ended && <p className="rounded-xl bg-accent-soft px-3 py-2 text-sm text-accent">{t("customerEnded")}</p>}
          {!ended && (
            <div className="flex items-end gap-2">
              <Textarea
                aria-label={t("yourTurn")}
                placeholder={t("yourTurn")}
                dir="auto"
                rows={2}
                value={text}
                maxLength={1000}
                className="min-h-[2.75rem] flex-1 resize-none"
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void send();
                  }
                }}
              />
              <Button size="icon" aria-label={t("send")} onClick={send} disabled={!text.trim() || thinking} className="size-11 rounded-2xl">
                <SendHorizontal className="rtl:-scale-x-100" aria-hidden />
              </Button>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Button variant={ended ? "primary" : "secondary"} onClick={finish} loading={finishing} disabled={!answered || thinking}>
              <Flag aria-hidden /> {t("finish")}
            </Button>
            {!answered && <span className="text-xs text-subtle">{t("replyFirst")}</span>}
          </div>
        </div>
      )}
      <Result s={s} />
    </div>
  );
}

export function PracticeTab() {
  const t = useTranslations("smart.practice");
  const tc = useTranslations("smart.common");
  const f = useFormat();
  const isAdmin = useCan("admin");
  const canEdit = useCan("agent");
  const list = useApi<Sparring[]>("/smart/sparring");
  const [picked, setCurrent] = React.useState<Sparring | null>(null);
  const [creating, setCreating] = React.useState(false);
  // Open on a practice still in progress; otherwise on the "new practice" form.
  const current = creating ? null : (picked ?? list.data?.find((x) => x.status === "running" && x.mode === "human") ?? null);

  const update = (s: Sparring) => {
    setCurrent(s);
    list.setData((rows) => {
      const all = rows ?? [];
      return all.some((x) => x.id === s.id) ? all.map((x) => (x.id === s.id ? s : x)) : [s, ...all];
    });
  };
  const remove = async (id: string) => {
    await api(`/smart/sparring/${id}`, { method: "DELETE" });
    if (current?.id === id) setCurrent(null);
    list.setData((rows) => (rows ?? []).filter((x) => x.id !== id));
  };

  if (list.error) return <LoadError onRetry={list.reload} />;
  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <Card className="flex flex-col gap-5 p-5 sm:p-6 animate-slide-up">
        <div className="flex items-start gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
            <Dumbbell className="size-5" aria-hidden />
          </div>
          <div className="min-w-0 flex-1">
            <h3 className="font-semibold tracking-tight">{t("title")}</h3>
            <p className="mt-0.5 text-sm text-muted">{t("description")}</p>
          </div>
          {canEdit && current && !creating && (
            <Button variant="secondary" size="sm" onClick={() => { setCurrent(null); setCreating(true); }}>
              <Plus aria-hidden /> {t("new")}
            </Button>
          )}
        </div>
        {!list.data ? (
          <Skeleton className="h-72 rounded-2xl" />
        ) : creating || !current ? (
          canEdit ? (
            <NewPractice onStarted={(s) => { setCreating(false); update(s); }} />
          ) : (
            <p className="text-sm text-muted">{tc("adminOnly")}</p>
          )
        ) : (
          <ActiveSession key={current.id} s={current} onChange={update} />
        )}
      </Card>

      <Card className="flex flex-col gap-3 self-start p-4 sm:p-5">
        <h3 className="text-sm font-semibold">{t("history")}</h3>
        {!list.data ? (
          <Skeleton className="h-40 rounded-2xl" />
        ) : list.data.length === 0 ? (
          <EmptyState icon={Sparkles} title={t("emptyHistory")} className="py-6" />
        ) : (
          <ul className="-mx-1 flex flex-col gap-1">
            {list.data.map((s) => (
              <li key={s.id} className="group flex items-center gap-1">
                <button
                  onClick={() => { setCreating(false); setCurrent(s); }}
                  className={cn(
                    "flex min-w-0 flex-1 items-center gap-3 rounded-xl px-2 py-2 text-start transition-colors hover:bg-surface-muted",
                    current?.id === s.id && !creating && "bg-surface-muted",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-9 shrink-0 items-center justify-center rounded-xl text-xs font-semibold tabular",
                      s.score === null ? "bg-surface-muted text-subtle" : scoreTone(s.score) === "success" ? "bg-success-soft text-success" : scoreTone(s.score) === "warning" ? "bg-warning-soft text-warning" : "bg-danger-soft text-danger",
                    )}
                  >
                    {s.score === null ? "—" : f.number(s.score)}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{s.persona.name}</span>
                    <span className="flex items-center gap-1.5 text-[11px] text-subtle">
                      {s.source === "nightly" ? <Moon className="size-3" aria-hidden /> : s.mode === "auto" ? <Bot className="size-3" aria-hidden /> : <UserRound className="size-3" aria-hidden />}
                      {s.source === "nightly" ? t("nightly") : t(`status.${s.status}`)} · {f.ago(s.created_at)}
                    </span>
                  </span>
                </button>
                {isAdmin && (
                  <ConfirmButton variant="ghost" size="icon" aria-label={tc("delete")} className="opacity-60 group-hover:opacity-100" onConfirm={() => remove(s.id)}>
                    <Trash2 aria-hidden />
                  </ConfirmButton>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
