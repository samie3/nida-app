"use client";
import { BookOpenText, Check, Pause, Play, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Badge, StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { fetchAudio } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { LLM_PROVIDERS, REALTIME_PROVIDERS, ROLES, SOUND_SLOTS, type Agent, type CatalogProvider, type SavedVoice, type Sound, type VoiceConfig } from "./types";

export type SectionProps = {
  draft: Agent;
  set: <K extends keyof Agent>(key: K, value: Agent[K]) => void;
  readOnly: boolean;
};

function Section({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">{children}</CardContent>
    </Card>
  );
}

function ToggleRow({ label, hint, checked, onChange, disabled, badge }: { label: string; hint: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; badge?: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 rounded-2xl bg-surface-muted/70 p-4">
      <div className="flex flex-col gap-0.5">
        <p className="flex items-center gap-2 text-sm font-medium">
          {label} {badge}
        </p>
        <p className="text-xs leading-relaxed text-subtle">{hint}</p>
      </div>
      <Switch checked={checked} onChange={onChange} label={label} disabled={disabled} />
    </div>
  );
}

// ---------------------------------------------------------------- persona
export function PersonaSection({ draft, set, readOnly }: SectionProps) {
  const t = useTranslations("agents");
  const toggleLang = (l: string) => {
    const has = draft.languages.includes(l);
    const next = has ? draft.languages.filter((x) => x !== l) : [...draft.languages, l];
    if (next.length) set("languages", next);
  };
  return (
    <div className="flex flex-col gap-4">
      <Section title={t("sections.identity")} description={t("sections.identityHint")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("fields.name")} htmlFor="f-name" hint={t("hints.name")}>
            <Input dir="auto" id="f-name" value={draft.name} maxLength={120} disabled={readOnly} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label={t("fields.role")} htmlFor="f-role">
            <Select id="f-role" value={draft.role} disabled={readOnly} onChange={(e) => set("role", e.target.value)}>
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {t(`roles.${r}`)}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Field label={t("fields.languages")} hint={t("hints.languages")}>
          <div className="flex gap-2">
            {["ar", "en"].map((l, i) => {
              const on = draft.languages.includes(l);
              return (
                <button
                  key={l}
                  type="button"
                  disabled={readOnly}
                  onClick={() => toggleLang(l)}
                  aria-pressed={on}
                  className={cn(
                    "flex items-center gap-2 rounded-xl border px-3.5 py-2 text-sm transition-all disabled:opacity-60",
                    on ? "border-accent bg-accent-soft font-medium text-accent" : "border-border text-muted hover:bg-surface-muted",
                  )}
                >
                  {on && <Check className="size-4" />}
                  {t(`lang.${l}`)}
                  {on && draft.languages[0] === l && draft.languages.length > 1 && i >= 0 && <span className="text-[11px] opacity-70">{t("primary")}</span>}
                </button>
              );
            })}
          </div>
        </Field>
        <Field label={t("fields.persona")} htmlFor="f-persona" hint={t("hints.persona")}>
          <Textarea id="f-persona" rows={4} value={draft.persona} disabled={readOnly} placeholder={t("placeholders.persona")} onChange={(e) => set("persona", e.target.value)} />
        </Field>
        <Field label={t("fields.goals")} htmlFor="f-goals" hint={t("hints.goals")}>
          <Textarea id="f-goals" rows={3} value={draft.goals} disabled={readOnly} placeholder={t("placeholders.goals")} onChange={(e) => set("goals", e.target.value)} />
        </Field>
      </Section>
    </div>
  );
}

// ---------------------------------------------------------------- script
export function ScriptSection({ draft, set, readOnly }: SectionProps) {
  const t = useTranslations("agents");
  const objections = draft.objections ?? [];
  const setObj = (i: number, k: "objection" | "answer", v: string) => set("objections", objections.map((o, j) => (j === i ? { ...o, [k]: v } : o)));
  return (
    <div className="flex flex-col gap-4">
      <Section title={t("sections.opening")} description={t("sections.openingHint")}>
        <Field label={t("fields.greeting")} htmlFor="f-greet" hint={t("hints.greeting")}>
          <Textarea id="f-greet" rows={2} value={draft.greeting} disabled={readOnly} onChange={(e) => set("greeting", e.target.value)} />
        </Field>
        <Field label={t("fields.instructions")} htmlFor="f-instr" hint={t("hints.instructions")}>
          <Textarea id="f-instr" rows={5} value={draft.instructions} disabled={readOnly} placeholder={t("placeholders.instructions")} onChange={(e) => set("instructions", e.target.value)} />
        </Field>
      </Section>
      <Section title={t("sections.objections")} description={t("sections.objectionsHint")}>
        {objections.length === 0 && <p className="rounded-2xl bg-surface-muted/70 p-4 text-sm text-subtle">{t("noObjections")}</p>}
        {objections.map((o, i) => (
          <div key={i} className="grid gap-2 rounded-2xl border border-border p-3 sm:grid-cols-[1fr_1.4fr_auto] sm:items-start">
            <Input dir="auto" aria-label={t("fields.objection")} placeholder={t("placeholders.objection")} value={o.objection} disabled={readOnly} onChange={(e) => setObj(i, "objection", e.target.value)} />
            <Textarea aria-label={t("fields.answer")} className="min-h-10" rows={2} placeholder={t("placeholders.answer")} value={o.answer} disabled={readOnly} onChange={(e) => setObj(i, "answer", e.target.value)} />
            {!readOnly && (
              <Button variant="ghost" size="icon" aria-label={t("removeObjection")} onClick={() => set("objections", objections.filter((_, j) => j !== i))}>
                <Trash2 />
              </Button>
            )}
          </div>
        ))}
        {!readOnly && (
          <Button variant="secondary" size="sm" className="self-start" onClick={() => set("objections", [...objections, { objection: "", answer: "" }])}>
            <Plus /> {t("addObjection")}
          </Button>
        )}
      </Section>
      <Section title={t("sections.closing")} description={t("sections.closingHint")}>
        <Field label={t("fields.polite_close")} htmlFor="f-close">
          <Textarea id="f-close" rows={2} value={draft.polite_close} disabled={readOnly} onChange={(e) => set("polite_close", e.target.value)} />
        </Field>
      </Section>
    </div>
  );
}

// ---------------------------------------------------------------- behaviour
export function BehaviourSection({ draft, set, readOnly }: SectionProps) {
  const t = useTranslations("agents");
  return (
    <div className="flex flex-col gap-4">
      <Section title={t("sections.conversation")} description={t("sections.conversationHint")}>
        <ToggleRow label={t("fields.wait_for_callee")} hint={t("hints.wait_for_callee")} checked={draft.wait_for_callee} disabled={readOnly} onChange={(v) => set("wait_for_callee", v)} />
        <ToggleRow label={t("fields.barge_in")} hint={t("hints.barge_in")} checked={draft.barge_in} disabled={readOnly} onChange={(v) => set("barge_in", v)} />
        <ToggleRow label={t("fields.fillers")} hint={t("hints.fillers")} checked={draft.fillers} disabled={readOnly} onChange={(v) => set("fillers", v)} />
        {draft.fillers && (
          <Field label={t("fields.filler_phrases")} htmlFor="f-fill" hint={t("hints.filler_phrases")}>
            <Textarea
              id="f-fill"
              rows={3}
              disabled={readOnly}
              value={(draft.filler_phrases ?? []).join("\n")}
              placeholder={t("placeholders.filler_phrases")}
              onChange={(e) => set("filler_phrases", e.target.value.split("\n").slice(0, 20))}
            />
          </Field>
        )}
        <ToggleRow
          label={t("fields.dialect_mirror")}
          hint={t("hints.dialect_mirror")}
          checked={draft.dialect_mirror}
          disabled={readOnly}
          onChange={(v) => set("dialect_mirror", v)}
          badge={<Badge>{t("offByDefault")}</Badge>}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("fields.silence_timeout_s")} htmlFor="f-sil" hint={t("hints.silence_timeout_s")}>
            <Input id="f-sil" type="number" min={3} max={30} value={draft.silence_timeout_s} disabled={readOnly} onChange={(e) => set("silence_timeout_s", Math.max(3, Math.min(30, Number(e.target.value) || 7)))} />
          </Field>
          <Field label={t("fields.max_silence_prompts")} htmlFor="f-sp" hint={t("hints.max_silence_prompts")}>
            <Input id="f-sp" type="number" min={0} max={5} value={draft.max_silence_prompts} disabled={readOnly} onChange={(e) => set("max_silence_prompts", Math.max(0, Math.min(5, Number(e.target.value) || 0)))} />
          </Field>
        </div>
      </Section>
      <Section title={t("sections.compliance")} description={t("sections.complianceHint")}>
        <ToggleRow label={t("fields.ai_disclosure")} hint={t("hints.ai_disclosure")} checked={draft.ai_disclosure} disabled={readOnly} onChange={(v) => set("ai_disclosure", v)} badge={<Badge tone="success">{t("recommended")}</Badge>} />
        {draft.ai_disclosure && (
          <Field label={t("fields.disclosure_line")} htmlFor="f-disc">
            <Input dir="auto" id="f-disc" value={draft.disclosure_line} disabled={readOnly} onChange={(e) => set("disclosure_line", e.target.value)} />
          </Field>
        )}
        <ToggleRow label={t("fields.recording_notice")} hint={t("hints.recording_notice")} checked={draft.recording_notice} disabled={readOnly} onChange={(v) => set("recording_notice", v)} />
        {draft.recording_notice && (
          <Field label={t("fields.recording_line")} htmlFor="f-rec">
            <Input dir="auto" id="f-rec" value={draft.recording_line} disabled={readOnly} onChange={(e) => set("recording_line", e.target.value)} />
          </Field>
        )}
        <ToggleRow label={t("fields.is_active")} hint={t("hints.is_active")} checked={draft.is_active} disabled={readOnly} onChange={(v) => set("is_active", v)} />
      </Section>
    </div>
  );
}

// ---------------------------------------------------------------- voice
export function usePreview() {
  const toast = useToast();
  const errorText = useErrorText();
  const [playing, setPlaying] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState<string | null>(null);
  const audio = React.useRef<HTMLAudioElement | null>(null);
  const stop = React.useCallback(() => {
    audio.current?.pause();
    audio.current = null;
    setPlaying(null);
  }, []);
  React.useEffect(() => stop, [stop]);
  const playUrl = React.useCallback(
    (key: string, url: string, revoke = false) => {
      stop();
      const el = new Audio(url);
      audio.current = el;
      el.onended = () => {
        setPlaying(null);
        if (revoke) URL.revokeObjectURL(url);
      };
      setPlaying(key);
      void el.play().catch(() => setPlaying(null));
    },
    [stop],
  );
  const preview = React.useCallback(
    async (provider: string, voiceId: string, text = "", speed = 1) => {
      const key = `${provider}:${voiceId}`;
      if (playing === key) return stop();
      setLoading(key);
      try {
        const url = await fetchAudio("/voice/preview", { provider, voice_id: voiceId, text, speed });
        playUrl(key, url, true);
      } catch (e) {
        toast(errorText(e), "error");
      } finally {
        setLoading(null);
      }
    },
    [playing, playUrl, stop, toast, errorText],
  );
  return { preview, playUrl, stop, playing, loading };
}

export function PlayButton({ active, loading, onClick, label }: { active: boolean; loading: boolean; onClick: () => void; label: string }) {
  return (
    <Button size="icon" variant={active ? "primary" : "secondary"} className="size-9 rounded-full" onClick={onClick} loading={loading} aria-label={label} title={label}>
      {!loading && (active ? <Pause /> : <Play className="rtl:-scale-x-100" />)}
    </Button>
  );
}

export function VoiceSection({ draft, set, readOnly }: SectionProps) {
  const t = useTranslations("agents");
  const tv = useTranslations("voice");
  const catalog = useApi<CatalogProvider[]>("/voice/catalog");
  const library = useApi<SavedVoice[]>("/voice/voices");
  const sounds = useApi<Sound[]>("/voice/sounds");
  const { preview, playing, loading } = usePreview();
  const v: VoiceConfig = {
    mode: "auto",
    realtime_provider: "",
    realtime_voice: "",
    llm_provider: "",
    llm_model: "",
    stt_provider: "",
    tts_provider: "",
    tts_voice: "",
    tts_voice_name: "",
    fallback_voices: {},
    speed: 1,
    ...draft.voice,
  };
  const setV = (patch: Partial<VoiceConfig>) => set("voice", { ...v, ...patch });
  const ttsProviders = (catalog.data ?? []).filter((p) => p.capabilities.includes("tts"));
  const byProvider = Object.fromEntries((catalog.data ?? []).map((p) => [p.provider, p]));

  // Voices offered for the chosen TTS provider: saved/cloned ones first, then the provider's stock voices.
  const ttsVoices = [
    ...(library.data ?? []).filter((x) => x.provider === v.tts_provider && x.status === "ready").map((x) => ({ id: x.provider_voice_id, name: x.name })),
    ...(byProvider[v.tts_provider]?.stock_voices ?? []).map((x) => ({ id: x.id, name: x.name })),
  ];
  const rtVoices = byProvider[v.realtime_provider || "gemini"]?.stock_voices ?? [];

  if (!catalog.data) return <Skeleton className="h-96 rounded-[var(--radius-card)]" />;

  return (
    <div className="flex flex-col gap-4">
      <Section title={t("sections.engine")} description={t("sections.engineHint")}>
        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label={t("fields.mode")}>
          {(["auto", "realtime", "pipeline"] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="radio"
              aria-checked={v.mode === m}
              disabled={readOnly}
              onClick={() => setV({ mode: m })}
              className={cn(
                "flex flex-col items-start gap-1 rounded-2xl border p-4 text-start transition-all disabled:opacity-60",
                v.mode === m ? "border-accent bg-accent-soft/60 shadow-sm" : "border-border hover:bg-surface-muted",
              )}
            >
              <span className="flex w-full items-center justify-between text-sm font-semibold">
                {t(`modes.${m}`)} {v.mode === m && <Check className="size-4 text-accent" />}
              </span>
              <span className="text-xs leading-relaxed text-subtle">{t(`modesHint.${m}`)}</span>
            </button>
          ))}
        </div>
        {v.mode !== "pipeline" && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.realtime_provider")} htmlFor="v-rtp" hint={t("hints.firstInOrder")}>
              <Select id="v-rtp" value={v.realtime_provider} disabled={readOnly} onChange={(e) => setV({ realtime_provider: e.target.value, realtime_voice: "" })}>
                <option value="">{t("useOrder")}</option>
                {REALTIME_PROVIDERS.map((p) => (
                  <option key={p} value={p}>
                    {byProvider[p]?.name ?? p}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("fields.realtime_voice")} htmlFor="v-rtv">
              <Select id="v-rtv" value={v.realtime_voice} disabled={readOnly} onChange={(e) => setV({ realtime_voice: e.target.value })}>
                <option value="">{t("defaultVoice")}</option>
                {rtVoices.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
        )}
      </Section>

      <Section title={t("sections.speaking")} description={t("sections.speakingHint")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("fields.tts_provider")} htmlFor="v-ttsp">
            <Select id="v-ttsp" value={v.tts_provider} disabled={readOnly} onChange={(e) => setV({ tts_provider: e.target.value, tts_voice: "", tts_voice_name: "" })}>
              <option value="">{t("useOrder")}</option>
              {ttsProviders.map((p) => (
                <option key={p.provider} value={p.provider}>
                  {p.name}
                  {p.keys === 0 ? ` — ${tv("noKey")}` : ""}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("fields.tts_voice")} htmlFor="v-ttsv" hint={ttsVoices.length ? undefined : t("hints.voiceFromStudio")}>
            <div className="flex gap-2">
              {ttsVoices.length ? (
                <Select
                  id="v-ttsv"
                  value={v.tts_voice}
                  disabled={readOnly || !v.tts_provider}
                  onChange={(e) => setV({ tts_voice: e.target.value, tts_voice_name: ttsVoices.find((x) => x.id === e.target.value)?.name ?? "" })}
                >
                  <option value="">{t("chooseVoice")}</option>
                  {ttsVoices.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))}
                </Select>
              ) : (
                <Input id="v-ttsv" dir="ltr" value={v.tts_voice} disabled={readOnly || !v.tts_provider} placeholder={t("placeholders.voiceId")} onChange={(e) => setV({ tts_voice: e.target.value })} />
              )}
              {v.tts_provider && v.tts_voice && (
                <PlayButton
                  label={tv("preview")}
                  active={playing === `${v.tts_provider}:${v.tts_voice}`}
                  loading={loading === `${v.tts_provider}:${v.tts_voice}`}
                  onClick={() => preview(v.tts_provider, v.tts_voice, draft.greeting.replace(/\{[a-z_]+\}/g, ""), v.speed)}
                />
              )}
            </div>
          </Field>
        </div>
        <Field label={`${t("fields.speed")} · ${v.speed.toFixed(2)}×`} htmlFor="v-speed">
          <input id="v-speed" type="range" min={0.7} max={1.3} step={0.05} value={v.speed} disabled={readOnly} onChange={(e) => setV({ speed: Number(e.target.value) })} className="accent-[var(--accent)]" />
        </Field>
        <Link href="/voice-studio" className="self-start text-sm text-accent hover:underline">
          {t("openVoiceStudio")}
        </Link>
      </Section>

      <Section title={t("sections.thinking")} description={t("sections.thinkingHint")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("fields.llm_provider")} htmlFor="v-llm" hint={t("hints.firstInOrder")}>
            <Select id="v-llm" value={v.llm_provider} disabled={readOnly} onChange={(e) => setV({ llm_provider: e.target.value })}>
              <option value="">{t("useOrder")}</option>
              {LLM_PROVIDERS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("fields.llm_model")} htmlFor="v-model" hint={t("hints.llm_model")}>
            <Input id="v-model" dir="ltr" value={v.llm_model} disabled={readOnly || !v.llm_provider} placeholder="gemini-2.5-flash" onChange={(e) => setV({ llm_model: e.target.value })} />
          </Field>
        </div>
      </Section>

      <Section title={t("sections.sounds")} description={t("sections.soundsHint")}>
        {!sounds.data ? (
          <Skeleton className="h-24" />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {SOUND_SLOTS.map((slot) => {
              const options = sounds.data!.filter((s) => s.kind === slot);
              return (
                <Field key={slot} label={tv(`kinds.${slot}`)} htmlFor={`s-${slot}`} hint={tv(`kindsHint.${slot}`)}>
                  <Select
                    id={`s-${slot}`}
                    disabled={readOnly || options.length === 0}
                    value={String(draft.sounds?.[slot] ?? "")}
                    onChange={(e) => {
                      const next = { ...(draft.sounds ?? {}) } as Record<string, string | number>;
                      if (e.target.value) next[slot] = e.target.value;
                      else delete next[slot];
                      set("sounds", next);
                    }}
                  >
                    <option value="">{options.length ? t("noSound") : t("noSoundsUploaded")}</option>
                    {options.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </Select>
                </Field>
              );
            })}
          </div>
        )}
      </Section>
      {v.tts_provider && byProvider[v.tts_provider] && (
        <p className="flex items-center gap-2 px-1 text-xs text-subtle">
          <StatusDot status={byProvider[v.tts_provider].health} /> {tv(`health.${byProvider[v.tts_provider].health}`)}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- knowledge
type Doc = { id: string; title: string; filename: string; status: string; chunks: number };

export function KnowledgeSection({ draft, set, readOnly }: SectionProps) {
  const t = useTranslations("agents");
  const { data } = useApi<Doc[]>("/knowledge");
  const selected = new Set(draft.knowledge_doc_ids ?? []);
  const toggle = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    set("knowledge_doc_ids", [...next]);
  };
  return (
    <Section title={t("sections.knowledge")} description={t("sections.knowledgeHint")}>
      {!data ? (
        <Skeleton className="h-40" />
      ) : data.length === 0 ? (
        <EmptyState
          icon={BookOpenText}
          title={t("noDocsTitle")}
          description={t("noDocsBody")}
          action={
            <Link href="/workspace?tab=knowledge" className="text-sm font-medium text-accent hover:underline">
              {t("goToKnowledge")}
            </Link>
          }
        />
      ) : (
        <>
          <div className={cn("rounded-2xl p-3 text-sm", selected.size ? "bg-surface-muted/70 text-muted" : "bg-accent-soft text-accent")}>
            {selected.size ? t("usingSome", { n: selected.size }) : t("usingAll")}
          </div>
          <ul className="flex flex-col gap-2">
            {data.map((d) => {
              const on = selected.has(d.id);
              return (
                <li key={d.id}>
                  <button
                    type="button"
                    disabled={readOnly}
                    onClick={() => toggle(d.id)}
                    aria-pressed={on}
                    className={cn(
                      "flex w-full items-center gap-3 rounded-2xl border p-3 text-start transition-all disabled:opacity-60",
                      on ? "border-accent bg-accent-soft/50" : "border-border hover:bg-surface-muted",
                    )}
                  >
                    <span className={cn("flex size-5 items-center justify-center rounded-md border", on ? "border-accent bg-accent text-accent-fg" : "border-border-strong")}>{on && <Check className="size-3.5" />}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium">{d.title}</span>
                      <span className="block truncate text-xs text-subtle">{t("chunks", { n: d.chunks })}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </Section>
  );
}
