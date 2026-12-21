"use client";
import { AudioLines, BookmarkPlus, FileAudio, Library, Mic2, Music, RefreshCw, Search, ShieldCheck, Square, Trash2, UploadCloud } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { PlayButton, usePreview } from "@/components/agents/sections";
import { SOUND_SLOTS, type CatalogProvider, type ProviderVoice, type SavedVoice, type Sound } from "@/components/agents/types";
import { useCan } from "@/components/shell/me-context";
import { FixHint } from "@/components/ui/fix-hint";
import { Badge, StatusDot } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------- browse providers
function BrowseTab() {
  const t = useTranslations("voice");
  const tc = useTranslations("common");
  const canEdit = useCan("agent");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const catalog = useApi<CatalogProvider[]>("/voice/catalog");
  const [provider, setProvider] = React.useState<string>("");
  const [query, setQuery] = React.useState("");
  const [sample, setSample] = React.useState("");
  const { preview, playing, loading } = usePreview();
  const tErr = useTranslations("errors");

  const list = catalog.data ?? [];
  const current = list.find((p) => p.provider === provider) ?? list.find((p) => p.keys > 0) ?? list[0];
  // Live list from the provider when we can (needs a key); otherwise its built-in voices.
  const live = current && current.can_list && current.keys > 0;
  const fetched = useApi<ProviderVoice[]>(live ? `/voice/providers/${current.provider}/voices` : null);
  const voices: ProviderVoice[] | null = !current ? null : !live ? current.stock_voices : fetched.loading ? null : (fetched.data ?? current.stock_voices);
  const voicesError = live && fetched.error && !fetched.loading ? (tErr.has(fetched.error) ? tErr(fetched.error) : tErr("generic")) : null;

  async function save(v: ProviderVoice) {
    try {
      await api("/voice/voices", { method: "POST", body: { name: v.name || v.id, provider: current!.provider, provider_voice_id: v.id, language: v.language?.startsWith("en") ? "en" : "ar" } });
      toast(t("savedToLibrary"));
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  if (catalog.error && !catalog.data)
    return (
      <Card>
        <EmptyState icon={RefreshCw} title={tc("offlineTitle")} description={errorText(catalog.error)} action={<Button variant="secondary" onClick={catalog.reload}>{tc("retry")}</Button>} />
      </Card>
    );
  if (!catalog.data || !current)
    return (
      <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
        <Skeleton className="h-80 rounded-[var(--radius-card)]" />
        <Skeleton className="h-80 rounded-[var(--radius-card)]" />
      </div>
    );

  const shown = (voices ?? []).filter((v) => !query || `${v.name} ${v.id} ${v.language ?? ""}`.toLowerCase().includes(query.toLowerCase()));

  return (
    <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
      <Card className="p-2">
        <ul className="flex gap-1 overflow-x-auto lg:flex-col" role="listbox" aria-label={t("providers")}>
          {list.map((p) => (
            <li key={p.provider} className="shrink-0">
              <button
                type="button"
                role="option"
                aria-selected={p.provider === current.provider}
                onClick={() => setProvider(p.provider)}
                className={cn(
                  "flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-start transition-all",
                  p.provider === current.provider ? "bg-accent-soft text-accent" : "hover:bg-surface-muted",
                )}
              >
                <span className="flex size-8 items-center justify-center rounded-xl bg-surface-solid text-sm font-semibold shadow-sm">{p.name.slice(0, 1)}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{p.name}</span>
                  <span className="block truncate text-[11px] text-subtle">{p.capabilities.map((c) => t(`caps.${c}`)).join(" · ")}</span>
                </span>
                <StatusDot status={p.health} />
              </button>
            </li>
          ))}
        </ul>
      </Card>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-border p-4 sm:p-5">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold">{current.name}</h2>
            {current.preview && <Badge tone="warning">{t("previewProvider")}</Badge>}
            {current.can_clone && <Badge tone="accent">{t("supportsCloning")}</Badge>}
            <span className="ms-auto">
              <StatusDot status={current.health} label={t(`health.${current.health}`)} />
            </span>
          </div>
          {current.keys === 0 && (
            <FixHint href="/integrations" action={t("addKey")} compact>
              {t("noKeyBody")}
            </FixHint>
          )}
          {voicesError && <p className="rounded-xl bg-danger-soft px-3 py-2 text-sm text-danger">{voicesError}</p>}
          <div className="grid gap-2 sm:grid-cols-[1fr_1.4fr]">
            <div className="relative">
              <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-subtle" />
              <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("searchVoices")} aria-label={t("searchVoices")} className="ps-9" />
            </div>
            <Input dir="auto" value={sample} onChange={(e) => setSample(e.target.value)} maxLength={300} placeholder={t("sampleText")} aria-label={t("sampleText")} />
          </div>
        </div>
        {!voices ? (
          <div className="p-5">
            <SkeletonRows rows={6} />
          </div>
        ) : shown.length === 0 ? (
          <EmptyState icon={AudioLines} title={t("noVoicesTitle")} description={current.can_list ? t("noVoicesBody") : t("noVoicesStock")} />
        ) : (
          <ul className="max-h-[60dvh] divide-y divide-[var(--border)] overflow-y-auto">
            {shown.map((v) => {
              const key = `${current.provider}:${v.id}`;
              return (
                <li key={v.id} className="flex items-center gap-3 px-4 py-3 transition hover:bg-surface-muted/50 sm:px-5">
                  {canEdit && current.can_preview && (current.keys > 0 || current.offline_preview) && (
                    <PlayButton label={t("preview")} active={playing === key} loading={loading === key} onClick={() => preview(current.provider, v.id, sample)} />
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{v.name || v.id}</p>
                    <p className="truncate text-xs text-subtle">
                      <span dir="ltr">{v.id}</span>
                      {v.language ? ` · ${t.has(`lang.${v.language}`) ? t(`lang.${v.language}`) : v.language}` : ""}
                      {v.gender ? ` · ${t(`gender.${v.gender}`)}` : ""}
                    </p>
                  </div>
                  {canAdmin && (
                    <Button size="icon" variant="ghost" onClick={() => save(v)} aria-label={t("save")}>
                      <BookmarkPlus />
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- my voices + cloning
function LibraryTab() {
  const t = useTranslations("voice");
  const tc = useTranslations("common");
  const f = useFormat();
  const canAdmin = useCan("admin");
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, error, reload } = useApi<SavedVoice[]>("/voice/voices");
  const catalog = useApi<CatalogProvider[]>("/voice/catalog");
  const { preview, playUrl, stop, playing, loading } = usePreview();
  const [cloning, setCloning] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [consent, setConsent] = React.useState(false);
  const [file, setFile] = React.useState<File | null>(null);
  const cloneProviders = (catalog.data ?? []).filter((p) => p.can_clone);

  async function clone(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!file) return;
    const fd = new FormData(e.currentTarget);
    fd.set("file", file);
    fd.set("consent", consent ? "true" : "false");
    setBusy(true);
    try {
      await api("/voice/clone", { method: "POST", form: fd });
      toast(t("cloned"));
      setCloning(false);
      setFile(null);
      setConsent(false);
      reload();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  }

  async function remove(v: SavedVoice) {
    try {
      await api(`/voice/voices/${v.id}`, { method: "DELETE" });
      toast(tc("deleted"));
      reload();
    } catch (err) {
      toast(errorText(err), "error");
    }
  }

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted">{t("libraryHint")}</p>
        {canAdmin && (
          <Button onClick={() => setCloning(true)}>
            <Mic2 /> {t("cloneVoice")}
          </Button>
        )}
      </div>
      <Card>
        {error && !data ? (
          <EmptyState icon={RefreshCw} title={tc("offlineTitle")} description={errorText(error)} action={<Button variant="secondary" onClick={reload}>{tc("retry")}</Button>} />
        ) : !data ? (
          <div className="p-5">
            <SkeletonRows rows={4} />
          </div>
        ) : data.length === 0 ? (
          <EmptyState icon={Library} className="py-14" title={t("libraryEmptyTitle")} description={t("libraryEmptyBody")} />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.map((v) => {
              const key = `${v.provider}:${v.provider_voice_id}`;
              const sampleKey = `sample:${v.id}`;
              return (
                <li key={v.id} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                  {canEdit && v.status === "ready" && <PlayButton label={t("preview")} active={playing === key} loading={loading === key} onClick={() => preview(v.provider, v.provider_voice_id)} />}
                  <div className="min-w-0 flex-1">
                    <p className="flex items-center gap-2 truncate text-sm font-medium">
                      {v.name}
                      <Badge tone={v.kind === "clone" ? "accent" : "neutral"}>{t(`voiceKinds.${v.kind}`)}</Badge>
                      {v.kind === "clone" && Boolean(v.meta?.consent) && <ShieldCheck className="size-4 text-success" aria-label={t("consentRecorded")} />}
                    </p>
                    <p className="truncate text-xs text-subtle">
                      {catalog.data?.find((p) => p.provider === v.provider)?.name ?? v.provider} · {t(`lang.${v.language}`)} · {f.date(v.created_at)}
                    </p>
                  </div>
                  {v.has_sample && (
                    <Button
                      size="icon"
                      variant="ghost"
                      aria-label={t("originalSample")}
                      onClick={() => (playing === sampleKey ? stop() : playUrl(sampleKey, `/api/voice/voices/${v.id}/sample`))}
                    >
                      {playing === sampleKey ? <Square /> : <FileAudio />}
                    </Button>
                  )}
                  {canAdmin && (
                    <ConfirmButton size="icon" aria-label={tc("delete")} onConfirm={() => remove(v)}>
                      <Trash2 />
                    </ConfirmButton>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <Sheet open={cloning} onClose={() => setCloning(false)} title={t("cloneVoice")} description={t("cloneHint")} closeLabel={tc("close")}>
        {cloneProviders.length === 0 ? (
          <EmptyState
            icon={Mic2}
            title={t("noCloneProvider")}
            description={t("noCloneProviderBody")}
            action={
              <Link href="/integrations" className={buttonVariants({ size: "sm" })}>
                {t("addKey")}
              </Link>
            }
          />
        ) : (
          <form className="flex flex-col gap-4" onSubmit={clone}>
            <Field label={t("voiceName")} htmlFor="c-name">
              <Input id="c-name" name="name" required maxLength={120} placeholder={t("voiceNamePlaceholder")} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t("provider")} htmlFor="c-prov">
                <Select id="c-prov" name="provider" defaultValue={cloneProviders.find((p) => p.keys > 0)?.provider ?? cloneProviders[0].provider}>
                  {cloneProviders.map((p) => (
                    <option key={p.provider} value={p.provider}>
                      {p.name}
                      {p.keys === 0 ? ` — ${t("noKey")}` : ""}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label={t("language")} htmlFor="c-lang">
                <Select id="c-lang" name="language" defaultValue="ar">
                  <option value="ar">{t("lang.ar")}</option>
                  <option value="en">{t("lang.en")}</option>
                </Select>
              </Field>
            </div>
            <Field label={t("sample")} hint={t("sampleHint")}>
              <label
                className={cn(
                  "flex cursor-pointer flex-col items-center gap-2 rounded-2xl border-2 border-dashed p-6 text-center transition",
                  file ? "border-accent bg-accent-soft/40" : "border-border hover:border-accent/60 hover:bg-surface-muted",
                )}
              >
                <UploadCloud className="size-7 text-accent" />
                <span className="text-sm font-medium">{file ? file.name : t("chooseAudio")}</span>
                <span className="text-xs text-subtle">{file ? `${f.number(Math.round(file.size / 1024))} KB` : t("audioTypes")}</span>
                <input type="file" accept="audio/*,.mp3,.wav,.m4a,.ogg,.webm" className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              </label>
            </Field>
            <label className="flex items-start gap-3 rounded-2xl bg-surface-muted p-4 text-sm">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-0.5 size-4 accent-[var(--accent)]" required />
              <span className="leading-relaxed">{t("consent")}</span>
            </label>
            <Button type="submit" loading={busy} disabled={!file || !consent}>
              <Mic2 /> {t("createClone")}
            </Button>
          </form>
        )}
      </Sheet>
    </>
  );
}

// ---------------------------------------------------------------- sound library
function SoundsTab() {
  const t = useTranslations("voice");
  const tc = useTranslations("common");
  const f = useFormat();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, error, reload } = useApi<Sound[]>("/voice/sounds");
  const [kind, setKind] = React.useState<string>("hold");
  const [uploading, setUploading] = React.useState(false);
  const inputRef = React.useRef<HTMLInputElement>(null);

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setUploading(true);
    for (const file of Array.from(files)) {
      const form = new FormData();
      form.set("file", file);
      form.set("kind", kind);
      try {
        await api("/voice/sounds", { method: "POST", form });
        toast(t("soundUploaded"));
      } catch (e) {
        toast(errorText(e), "error");
      }
    }
    setUploading(false);
    if (inputRef.current) inputRef.current.value = "";
    reload();
  }

  async function remove(s: Sound) {
    try {
      await api(`/voice/sounds/${s.id}`, { method: "DELETE" });
      toast(tc("deleted"));
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {canAdmin && (
        <Card className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:p-5">
          <div className="flex-1">
            <p className="font-semibold">{t("uploadSound")}</p>
            <p className="text-sm text-muted">{t("uploadSoundHint")}</p>
          </div>
          <Select value={kind} onChange={(e) => setKind(e.target.value)} aria-label={t("soundKind")} className="sm:w-44">
            {SOUND_SLOTS.map((k) => (
              <option key={k} value={k}>
                {t(`kinds.${k}`)}
              </option>
            ))}
          </Select>
          <input ref={inputRef} type="file" accept="audio/mpeg,audio/wav,audio/ogg,audio/mp4,.mp3,.wav,.ogg,.m4a" multiple className="sr-only" onChange={(e) => upload(e.target.files)} id="sound-file" />
          <Button onClick={() => inputRef.current?.click()} loading={uploading}>
            <UploadCloud /> {t("chooseFiles")}
          </Button>
        </Card>
      )}
      {error && !data ? (
        <Card>
          <EmptyState icon={RefreshCw} title={tc("offlineTitle")} description={errorText(error)} action={<Button variant="secondary" onClick={reload}>{tc("retry")}</Button>} />
        </Card>
      ) : !data ? (
        <Skeleton className="h-64 rounded-[var(--radius-card)]" />
      ) : data.length === 0 ? (
        <Card>
          <EmptyState icon={Music} className="py-14" title={t("soundsEmptyTitle")} description={t("soundsEmptyBody")} />
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {SOUND_SLOTS.filter((k) => data.some((s) => s.kind === k)).map((k) => (
            <Card key={k} className="overflow-hidden">
              <div className="border-b border-border px-5 py-3">
                <p className="font-semibold">{t(`kinds.${k}`)}</p>
                <p className="text-xs text-subtle">{t(`kindsHint.${k}`)}</p>
              </div>
              <ul className="divide-y divide-[var(--border)]">
                {data
                  .filter((s) => s.kind === k)
                  .map((s) => (
                    <li key={s.id} className="flex flex-col gap-2 px-5 py-3">
                      <div className="flex items-center gap-2">
                        <Music className="size-4 text-accent" />
                        <p className="min-w-0 flex-1 truncate text-sm font-medium">{s.name}</p>
                        <span className="text-xs text-subtle tabular">{f.number(Math.round(s.size_bytes / 1024))} KB</span>
                        {canAdmin && (
                          <ConfirmButton size="icon" className="size-8" aria-label={tc("delete")} onConfirm={() => remove(s)}>
                            <Trash2 />
                          </ConfirmButton>
                        )}
                      </div>
                      <audio controls preload="none" src={`/api/voice/sounds/${s.id}/file`} className="h-9 w-full" />
                    </li>
                  ))}
              </ul>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

const TABS = ["browse", "library", "sounds"] as const;
type Tab = (typeof TABS)[number];
const ICONS = { browse: AudioLines, library: Library, sounds: Music };

function VoiceStudioInner() {
  const t = useTranslations("voice");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = (TABS.includes(params.get("tab") as Tab) ? params.get("tab") : "browse") as Tab;
  const setTab = (v: Tab) => router.replace(v === "browse" ? pathname : `${pathname}?tab=${v}`, { scroll: false });
  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <div className="mb-5">
        <Tabs label={t("title")} value={tab} onChange={setTab} items={TABS.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))} />
      </div>
      <div key={tab} className="animate-fade-in">
        {tab === "browse" && <BrowseTab />}
        {tab === "library" && <LibraryTab />}
        {tab === "sounds" && <SoundsTab />}
      </div>
    </>
  );
}

export default function VoiceStudioPage() {
  return (
    <React.Suspense>
      <VoiceStudioInner />
    </React.Suspense>
  );
}
