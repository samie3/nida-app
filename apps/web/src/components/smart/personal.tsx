"use client";
import { CalendarDays, Gift, Languages, Mic2, Plus, Search, ShieldCheck, Trash2, UserRound, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { FixHint } from "@/components/ui/fix-hint";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { fieldsOk } from "@/lib/validity";
import { useHour } from "./best-time";
import { LoadError, Section, useSmartSettings } from "./shared";
import { DIALECTS, type Research, type RuleField, type VoiceLite, type VoiceRule } from "./types";

const FIELDS: RuleField[] = ["gender", "dialect", "city", "language", "tag"];

function VoiceSelect({ voices, value, onChange, id, emptyLabel }: { voices: VoiceLite[]; value: string; onChange: (v: string) => void; id: string; emptyLabel: string }) {
  return (
    <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{emptyLabel}</option>
      {voices.map((v) => (
        <option key={v.id} value={v.id}>
          {v.name} · {v.provider}
        </option>
      ))}
    </Select>
  );
}

function ValueInput({ field, value, onChange, id }: { field: RuleField; value: string; onChange: (v: string) => void; id: string }) {
  const t = useTranslations("smart.personal");
  const tags = useApi<{ id: string; name: string }[]>(field === "tag" ? "/tags" : null);
  if (field === "gender")
    return (
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        <option value="male">{t("gender.male")}</option>
        <option value="female">{t("gender.female")}</option>
      </Select>
    );
  if (field === "dialect")
    return (
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        {DIALECTS.map((d) => (
          <option key={d} value={d}>
            {t(`dialects.${d}`)}
          </option>
        ))}
      </Select>
    );
  if (field === "language")
    return (
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        <option value="ar">العربية</option>
        <option value="en">English</option>
      </Select>
    );
  if (field === "tag")
    return (
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        {(tags.data ?? []).map((tg) => (
          <option key={tg.id} value={tg.id}>
            {tg.name}
          </option>
        ))}
      </Select>
    );
  return <Input id={id} value={value} onChange={(e) => onChange(e.target.value)} placeholder={t("value")} />;
}

function VoiceRules({ voices, canEdit }: { voices: VoiceLite[]; canEdit: boolean }) {
  const t = useTranslations("smart.personal");
  const tfix = useTranslations("fix");
  const tc = useTranslations("smart.common");
  const settings = useSmartSettings();
  const [editRules, setRules] = React.useState<VoiceRule[] | null>(null);
  const [editDialects, setDialects] = React.useState<Record<string, string> | null>(null);
  const rules = editRules ?? settings.data?.voice_rules ?? null;
  const dialects = editDialects ?? ((settings.data?.dialect_voices ?? {}) as Record<string, string>);
  if (!settings.data || rules === null) return <Skeleton className="h-64 rounded-[var(--radius-card)]" />;
  const complete = rules.every((r) => r.equals.trim() && r.voice_id);
  return (
    <>
      <Section icon={Mic2} title={t("voicesTitle")} description={t("voicesText")}>
        {voices.length === 0 && (
          <FixHint href="/voice-studio" action={tfix("openVoiceStudio")} compact>
            {t("noVoices")}
          </FixHint>
        )}
        {rules.length === 0 ? (
          <p className="text-sm text-subtle">{t("noRules")}</p>
        ) : (
          <ol className="flex flex-col gap-3">
            {rules.map((r, i) => (
              <li key={i} className="grid items-end gap-2 rounded-2xl bg-surface-muted p-3 sm:grid-cols-[120px_1fr_1fr_auto]">
                <Field label={t("field.gender").length ? `${i + 1}.` : ""} htmlFor={`vr-f-${i}`}>
                  <Select id={`vr-f-${i}`} value={r.field} disabled={!canEdit}
                    onChange={(e) => setRules(rules.map((x, j) => (j === i ? { ...x, field: e.target.value as RuleField, equals: "" } : x)))}>
                    {FIELDS.map((fl) => (
                      <option key={fl} value={fl}>
                        {t(`field.${fl}`)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label={t("value")} htmlFor={`vr-v-${i}`}>
                  <ValueInput id={`vr-v-${i}`} field={r.field} value={r.equals} onChange={(v) => setRules(rules.map((x, j) => (j === i ? { ...x, equals: v } : x)))} />
                </Field>
                <Field label={t("chooseVoice")} htmlFor={`vr-voice-${i}`}>
                  <VoiceSelect id={`vr-voice-${i}`} voices={voices} value={r.voice_id} emptyLabel="—"
                    onChange={(v) => setRules(rules.map((x, j) => (j === i ? { ...x, voice_id: v } : x)))} />
                </Field>
                {canEdit && (
                  <Button variant="ghost" size="icon" aria-label={tc("delete")} onClick={() => setRules(rules.filter((_, j) => j !== i))}>
                    <Trash2 aria-hidden />
                  </Button>
                )}
              </li>
            ))}
          </ol>
        )}
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" disabled={voices.length === 0}
              onClick={() => setRules([...rules, { field: "gender", equals: "", voice_id: "" }])}>
              <Plus aria-hidden /> {t("addRule")}
            </Button>
            <Button size="sm" disabled={!complete} loading={settings.saving !== null} onClick={() => settings.patch({ voice_rules: rules })}>
              {tc("save")}
            </Button>
          </div>
        )}
      </Section>

      <Section icon={Languages} title={t("dialectTitle")} description={t("dialectText")}>
        <p className="text-xs text-subtle">{t("dialectOffNote")}</p>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {DIALECTS.map((d) => (
            <Field key={d} label={t(`dialects.${d}`)} htmlFor={`dv-${d}`}>
              <VoiceSelect id={`dv-${d}`} voices={voices} value={dialects[d] ?? ""} emptyLabel={tc("none")}
                onChange={(v) => setDialects({ ...dialects, [d]: v })} />
            </Field>
          ))}
        </div>
        {canEdit && (
          <div>
            <Button size="sm" loading={settings.saving !== null}
              onClick={() => settings.patch({ dialect_voices: Object.fromEntries(Object.entries(dialects).filter(([, v]) => v)) })}>
              {tc("save")}
            </Button>
          </div>
        )}
      </Section>
    </>
  );
}

type ContactRow = { id: string; full_name: string; phone: string | null; company_name?: string | null };
type LeadProfile = { gender: string | null; dialect: string | null; voice_id: string | null; no_research: boolean | null };

function LeadPanel({ voices }: { voices: VoiceLite[] }) {
  const t = useTranslations("smart.personal");
  const f = useFormat();
  const hour = useHour();
  const toast = useToast();
  const errText = useErrorText();
  const canEdit = useCan("agent");
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [picked, setPicked] = React.useState<ContactRow | null>(null);
  React.useEffect(() => {
    const id = setTimeout(() => setDebounced(q.trim()), 250);
    return () => clearTimeout(id);
  }, [q]);
  const results = useApi<{ items: ContactRow[] }>(debounced && !picked ? `/contacts?q=${encodeURIComponent(debounced)}&page_size=6` : null);
  const profile = useApi<LeadProfile>(picked ? `/smart/contacts/${picked.id}/profile` : null);
  const research = useApi<Research>(picked ? `/smart/research/contacts/${picked.id}` : null);
  const best = useApi<{ best_hours: number[]; contact_samples: number; learning: boolean }>(picked ? `/smart/best-time/contacts/${picked.id}` : null);
  const choice = useApi<{ choice: { source: "lead" | "dialect" | "rule"; voice: { name: string; provider: string } } | null }>(
    picked ? `/smart/voices/contacts/${picked.id}?t=${profile.data ? JSON.stringify(profile.data).length : 0}` : null,
  );
  const [busy, setBusy] = React.useState(false);

  const setProfile = async (body: Record<string, unknown>) => {
    if (!picked) return;
    try {
      const next = await api<LeadProfile>(`/smart/contacts/${picked.id}/profile`, { method: "PATCH", body });
      profile.setData(next);
      choice.reload();
    } catch (e) {
      toast(errText(e), "error");
    }
  };
  const runResearch = async () => {
    if (!picked) return;
    setBusy(true);
    try {
      research.setData(await api<Research>(`/smart/research/contacts/${picked.id}`, { method: "POST" }));
    } catch (e) {
      toast(errText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  const forget = async () => {
    if (!picked) return;
    await api(`/smart/research/contacts/${picked.id}`, { method: "DELETE" });
    research.reload();
  };

  return (
    <Section icon={UserRound} title={t("leadTitle")} description={t("leadText")}>
      {!picked ? (
        <div className="relative">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-subtle" aria-hidden />
          <Input className="ps-9" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} />
          {debounced && (
            <ul className="mt-2 flex flex-col divide-y divide-border overflow-hidden rounded-2xl border border-border">
              {results.loading && <li className="p-3"><Skeleton className="h-5 w-40" /></li>}
              {results.data?.items.length === 0 && <li className="p-3 text-sm text-subtle">{t("noResults")}</li>}
              {results.data?.items.map((c) => (
                <li key={c.id}>
                  <button className="flex w-full items-center justify-between gap-3 p-3 text-start hover:bg-surface-muted" onClick={() => setPicked(c)}>
                    <span className="truncate text-sm font-medium">{c.full_name || "—"}</span>
                    <Phone value={c.phone} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex items-center gap-3 rounded-2xl bg-surface-muted p-3">
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium">{picked.full_name || "—"}</p>
              <Phone value={picked.phone} />
            </div>
            <Button variant="ghost" size="icon" aria-label={t("search")} onClick={() => { setPicked(null); setQ(""); }}>
              <X aria-hidden />
            </Button>
          </div>
          {profile.data && (
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label={t("leadGender")} htmlFor="lp-g">
                <Select id="lp-g" disabled={!canEdit} value={profile.data.gender ?? ""} onChange={(e) => setProfile({ gender: e.target.value })}>
                  <option value="">{t("unknown")}</option>
                  <option value="male">{t("gender.male")}</option>
                  <option value="female">{t("gender.female")}</option>
                </Select>
              </Field>
              <Field label={t("leadDialect")} htmlFor="lp-d">
                <Select id="lp-d" disabled={!canEdit} value={profile.data.dialect ?? ""} onChange={(e) => setProfile({ dialect: e.target.value })}>
                  <option value="">{t("unknown")}</option>
                  {DIALECTS.map((d) => (
                    <option key={d} value={d}>
                      {t(`dialects.${d}`)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label={t("leadVoice")} htmlFor="lp-v">
                <VoiceSelect id="lp-v" voices={voices} value={profile.data.voice_id ?? ""} emptyLabel={t("agentVoice")}
                  onChange={(v) => setProfile(v ? { voice_id: v } : { clear_voice: true })} />
              </Field>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-2xl border border-border p-3">
              <p className="text-xs text-muted">{t("chosenVoice")}</p>
              <p className="mt-1 text-sm font-medium">
                {choice.data?.choice ? (
                  <>
                    {choice.data.choice.voice.name} <Badge tone="accent" className="ms-1">{t(`via.${choice.data.choice.source}`)}</Badge>
                  </>
                ) : (
                  t("agentVoice")
                )}
              </p>
            </div>
            <div className="rounded-2xl border border-border p-3">
              <p className="text-xs text-muted">{t("bestHours")}</p>
              <p className="mt-1 text-sm font-medium tabular">{best.data?.best_hours.length ? best.data.best_hours.map(hour).join(" · ") : "—"}</p>
            </div>
          </div>
          <div className="flex flex-col gap-2 rounded-2xl border border-border p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm font-semibold">{t("research")}</p>
              {research.data && <Badge tone={research.data.status === "done" ? "success" : research.data.status === "failed" ? "danger" : "neutral"}>{t(`researchStatus.${research.data.status}`)}</Badge>}
            </div>
            {research.data?.status === "done" && (
              <>
                <p className="text-sm">{research.data.summary}</p>
                {!!research.data.hooks?.length && (
                  <ul className="flex flex-wrap gap-2">
                    {research.data.hooks.map((h) => (
                      <li key={h} className="rounded-full bg-accent-soft px-3 py-1 text-xs text-accent">{h}</li>
                    ))}
                  </ul>
                )}
                {research.data.data?.website && (
                  <p className="text-xs text-subtle" dir="ltr">{t("source")}: {research.data.data.website}</p>
                )}
                {research.data.expires_at && <p className="text-xs text-subtle">{t("expires", { when: f.date(research.data.expires_at) })}</p>}
              </>
            )}
            {research.data?.status === "skipped" && research.data.skip_reason && (
              <p className="text-sm text-muted">{t(`skip.${research.data.skip_reason}` as "skip.disabled")}</p>
            )}
            <div className="flex flex-wrap items-center gap-2 pt-1">
              {canEdit && (
                <Button size="sm" variant="secondary" loading={busy} onClick={runResearch}>
                  <Search aria-hidden /> {t("researchNow")}
                </Button>
              )}
              {canEdit && research.data?.status === "done" && (
                <Button size="sm" variant="ghost" onClick={forget}>
                  <Trash2 aria-hidden /> {t("forget")}
                </Button>
              )}
              {profile.data && canEdit && (
                <label className="ms-auto flex items-center gap-2 text-xs text-muted">
                  <Switch checked={!!profile.data.no_research} onChange={(v) => setProfile({ no_research: v })} label={t("noResearch")} />
                  {t("noResearch")}
                </label>
              )}
            </div>
          </div>
        </div>
      )}
    </Section>
  );
}

export function PersonalTab() {
  const t = useTranslations("smart.personal");
  const tc = useTranslations("smart.common");
  const f = useFormat();
  const isAdmin = useCan("admin");
  const settings = useSmartSettings();
  const voices = useApi<VoiceLite[]>("/voice/voices");
  const [editRef, setRef] = React.useState<{ ar: string; en: string } | null>(null);
  const [editRetention, setRetention] = React.useState<number | null>(null);
  const ref = editRef ?? (settings.data ? { ar: settings.data.referral_text_ar, en: settings.data.referral_text_en } : null);
  const retention = editRetention ?? settings.data?.enrichment_retention_days ?? null;
  const [today] = React.useState(() => new Date().toISOString());
  if (settings.error) return <LoadError onRetry={settings.reload} />;
  if (!settings.data || !ref) return <Skeleton className="h-96 rounded-[var(--radius-card)]" />;
  const s = settings.data;
  const providers = s.enrichment_providers;
  return (
    <div className="grid gap-5 xl:grid-cols-2">
      <div className="flex flex-col gap-5">
        <Section icon={Search} title={t("researchTitle")} description={t("researchText")}
          checked={s.enrichment_enabled} disabled={!isAdmin} onToggle={(v) => settings.patch({ enrichment_enabled: v })}>
          <p className="flex gap-2 rounded-xl bg-surface-muted px-3 py-2 text-xs text-muted">
            <ShieldCheck className="size-4 shrink-0 text-success" aria-hidden /> {t("pdpl")}
          </p>
          <div className="flex flex-col gap-2">
            <p className="text-sm font-medium">{t("providers")}</p>
            {(["company", "website"] as const).map((p) => (
              <label key={p} className="flex items-center justify-between gap-3 text-sm">
                {t(`provider.${p}`)}
                <Switch
                  checked={providers.includes(p)}
                  disabled={!isAdmin}
                  label={t(`provider.${p}`)}
                  onChange={(v) => settings.patch({ enrichment_providers: v ? [...providers, p] : providers.filter((x) => x !== p) })}
                />
              </label>
            ))}
          </div>
          <div className="flex items-end gap-2">
            <Field label={t("retention")} htmlFor="rs-ret" className="flex-1">
              <Input
                id="rs-ret"
                type="number"
                required
                min={1}
                max={730}
                step={1}
                value={retention === null ? 180 : Number.isNaN(retention) ? "" : retention}
                disabled={!isAdmin}
                onChange={(e) => setRetention(e.target.value === "" ? Number.NaN : Number(e.target.value))}
              />
            </Field>
            {isAdmin && (
              <Button variant="secondary" onClick={() => fieldsOk("rs-ret") && settings.patch({ enrichment_retention_days: retention ?? 180 })}>
                {tc("save")}
              </Button>
            )}
          </div>
        </Section>

        <Section icon={Gift} title={t("referralTitle")} description={t("referralText")}
          checked={s.referral_enabled} disabled={!isAdmin} onToggle={(v) => settings.patch({ referral_enabled: v })}>
          <Field label={t("referralAr")} htmlFor="rf-ar">
            <Textarea id="rf-ar" dir="rtl" rows={2} maxLength={500} value={ref.ar} disabled={!isAdmin} placeholder={t("referralPlaceholderAr")} onChange={(e) => setRef({ ...ref, ar: e.target.value })} />
          </Field>
          <Field label={t("referralEn")} htmlFor="rf-en">
            <Textarea id="rf-en" dir="ltr" rows={2} maxLength={500} value={ref.en} disabled={!isAdmin} placeholder={t("referralPlaceholderEn")} onChange={(e) => setRef({ ...ref, en: e.target.value })} />
          </Field>
          {isAdmin && (
            <div>
              <Button size="sm" onClick={() => settings.patch({ referral_text_ar: ref.ar.trim(), referral_text_en: ref.en.trim() })}>
                {tc("save")}
              </Button>
            </div>
          )}
        </Section>

        <Section icon={CalendarDays} title={t("hijriTitle")} description={t("hijriText")}
          checked={s.hijri_dates} disabled={!isAdmin} onToggle={(v) => settings.patch({ hijri_dates: v })}>
          <p className="rounded-xl bg-accent-soft px-3 py-2 text-sm text-accent">
            {t("hijriExample", { hijri: `${f.hijri(today)} · ${f.date(today)}` })}
          </p>
        </Section>
        <LeadPanel voices={voices.data ?? []} />
      </div>
      <div className="flex flex-col gap-5">
        <VoiceRules voices={voices.data ?? []} canEdit={isAdmin} />
      </div>
    </div>
  );
}
