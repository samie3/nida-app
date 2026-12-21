"use client";
import { ArrowRight, AudioLines, BookOpenText, History, MessageSquareText, MessagesSquare, PowerOff, RefreshCw, Save, SlidersHorizontal, Trash2, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { useParams, useSearchParams } from "next/navigation";
import * as React from "react";
import { HistorySection } from "@/components/agents/history";
import { BehaviourSection, KnowledgeSection, PersonaSection, ScriptSection, VoiceSection } from "@/components/agents/sections";
import { TestPanel } from "@/components/agents/test-panel";
import type { Agent } from "@/components/agents/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

const TABS = ["persona", "script", "behaviour", "voice", "knowledge", "history"] as const;
type Tab = (typeof TABS)[number];
const ICONS = { persona: UserRound, script: MessageSquareText, behaviour: SlidersHorizontal, voice: AudioLines, knowledge: BookOpenText, history: History };
const EDITABLE: (keyof Agent)[] = [
  "name", "role", "persona", "greeting", "goals", "instructions", "languages", "objections", "polite_close",
  "disclosure_line", "recording_line", "knowledge_doc_ids", "ai_disclosure", "recording_notice", "dialect_mirror",
  "wait_for_callee", "barge_in", "fillers", "filler_phrases", "silence_timeout_s", "max_silence_prompts", "voice", "sounds", "is_active",
];

function diff(a: Agent, b: Agent): Partial<Agent> {
  const out: Record<string, unknown> = {};
  for (const k of EDITABLE) if (JSON.stringify(a[k]) !== JSON.stringify(b[k])) out[k] = b[k];
  if ("objections" in out) out.objections = b.objections.filter((o) => o.objection.trim());
  if ("filler_phrases" in out) out.filler_phrases = b.filler_phrases.map((x) => x.trim()).filter(Boolean);
  return out as Partial<Agent>;
}

function EditorInner() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations("agents");
  const tc = useTranslations("common");
  const f = useFormat();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const tab = (TABS.includes(params.get("tab") as Tab) ? params.get("tab") : "persona") as Tab;
  const setTab = (v: Tab) => router.replace(v === "persona" ? pathname : `${pathname}?tab=${v}`, { scroll: false });

  const { data, error, reload, setData } = useApi<Agent>(`/agents/${id}`);
  // Local edits on top of the saved agent (null = nothing changed).
  const [edits, setEdits] = React.useState<Agent | null>(null);
  const draft = edits ?? data;
  const setDraft = setEdits;
  const [note, setNote] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  const changes = data && draft ? diff(data, draft) : {};
  const dirty = Object.keys(changes).length > 0;
  const set = <K extends keyof Agent>(key: K, value: Agent[K]) => setEdits((d) => { const base = d ?? data; return base ? { ...base, [key]: value } : d; });

  // Warn before leaving with unsaved changes.
  React.useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  async function save() {
    if (!dirty) return;
    setSaving(true);
    try {
      const a = await api<Agent>(`/agents/${id}`, { method: "PATCH", body: { ...changes, version_note: note } });
      setData(a);
      setDraft(null);
      setNote("");
      toast(t("savedVersion", { n: f.number(a.version) }));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    try {
      await api(`/agents/${id}`, { method: "DELETE" });
      toast(tc("deleted"));
      router.push("/agent-studio");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  if (error && !data)
    return (
      <Card>
        <EmptyState
          icon={RefreshCw}
          title={error === "not_found" ? t("notFound") : tc("offlineTitle")}
          description={errorText(error)}
          action={
            error === "not_found" ? (
              <Link href="/agent-studio" className="text-sm font-medium text-accent">
                {t("backToAgents")}
              </Link>
            ) : (
              <Button variant="secondary" onClick={reload}>
                <RefreshCw /> {tc("retry")}
              </Button>
            )
          }
        />
      </Card>
    );

  if (!draft || !data)
    return (
      <div className="flex flex-col gap-4" role="status" aria-label={tc("loading")}>
        <Skeleton className="h-16 w-72" />
        <Skeleton className="h-11 w-full max-w-xl" />
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_400px]">
          <Skeleton className="h-[480px] rounded-[var(--radius-card)]" />
          <Skeleton className="h-[480px] rounded-[var(--radius-card)]" />
        </div>
      </div>
    );

  const readOnly = !canAdmin;
  const props = { draft, set, readOnly };

  return (
    <div className="flex flex-col gap-5 pb-24">
      <div className="flex items-center justify-between gap-3 animate-slide-up">
        <div className="flex min-w-0 items-center gap-3">
          <Link href="/agent-studio" aria-label={t("backToAgents")} className="rounded-full p-2 text-muted transition hover:bg-surface-muted hover:text-fg">
            <ArrowRight className="size-5 ltr:rotate-180" />
          </Link>
          <div className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-accent to-accent-hover text-lg font-semibold text-accent-fg shadow-sm">{draft.name.slice(0, 1) || "?"}</div>
          <div className="min-w-0">
            <h1 className="truncate text-2xl font-semibold tracking-tight">{draft.name || t("untitled")}</h1>
            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-sm text-muted">
              <span>{t(`roles.${draft.role}`)}</span>
              <Badge tone="accent">{t("versionN", { n: f.number(data.version) })}</Badge>
              {!draft.is_active && <Badge tone="warning" icon={PowerOff}>{t("inactive")}</Badge>}
            </div>
          </div>
        </div>
        {canAdmin && (
          <ConfirmButton size="icon" variant="ghost" onConfirm={remove} aria-label={tc("delete")} title={tc("delete")}>
            <Trash2 />
          </ConfirmButton>
        )}
      </div>
      {readOnly && <p className="rounded-2xl bg-surface-muted p-3 text-sm text-muted">{tc("noPermission")}</p>}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_400px]">
        <div className="flex min-w-0 flex-col gap-4">
          <Tabs label={t("title")} value={tab} onChange={setTab} items={TABS.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))} />
          <div key={tab} className="animate-fade-in">
            {tab === "persona" && <PersonaSection {...props} />}
            {tab === "script" && <ScriptSection {...props} />}
            {tab === "behaviour" && <BehaviourSection {...props} />}
            {tab === "voice" && <VoiceSection {...props} />}
            {tab === "knowledge" && <KnowledgeSection {...props} />}
            {tab === "history" && (
              <HistorySection
                agent={data}
                onRestored={(a) => {
                  setData(a);
                  setDraft(null);
                }}
              />
            )}
          </div>
        </div>
        <div className="lg:sticky lg:top-6">
          <TestPanel agentId={data.id} version={data.version} dirty={dirty} />
          <p className="mt-2 flex items-center gap-1.5 px-2 text-xs text-subtle">
            <MessagesSquare className="size-3.5" /> {t("test.sameAsCall")}
          </p>
        </div>
      </div>

      {canAdmin && dirty && (
        <div className="fixed inset-x-0 bottom-20 z-40 flex justify-center px-4 lg:bottom-6 lg:ps-[264px]">
          <div className="material flex w-full max-w-2xl items-center gap-2 rounded-2xl p-2 shadow-2xl animate-slide-up">
            <span className="hidden whitespace-nowrap ps-2 text-sm font-medium sm:inline">{t("unsaved", { n: f.number(Object.keys(changes).length) })}</span>
            <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder={t("versionNote")} aria-label={t("versionNote")} className="h-9 flex-1" />
            <Button size="sm" variant="ghost" onClick={() => setDraft(null)}>
              {tc("cancel")}
            </Button>
            <Button size="sm" onClick={save} loading={saving}>
              {!saving && <Save />} {tc("save")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function AgentEditorPage() {
  return (
    <React.Suspense>
      <EditorInner />
    </React.Suspense>
  );
}
