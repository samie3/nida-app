"use client";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { PhoneInput, setPhoneRegion } from "@/components/ui/phone-input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useApi } from "@/lib/use-api";
import { REGIONS } from "@/lib/phone";
import { applyMagic, joinList, productsToSave, type FillTarget, type MagicProduct, type MagicResult } from "@/lib/magic-fill";
import { cn } from "@/lib/utils";
import { FILLED, MagicFill, MagicProducts } from "./magic-fill";

type Hours = Record<string, [string, string] | null>;
type Profile = {
  name: string;
  sector: string;
  description: string;
  tone: string;
  website: string;
  phone: string;
  hours: Hours;
  locations: string[];
  /** Country for numbers typed without a country code (+966 …). */
  phone_region?: string;
};

// Starter sector templates (labels translated). Orgs can also type their own.
const SECTORS = ["clinic", "hospital", "college", "travel", "real_estate", "ecommerce", "restaurant", "b2b", "other"];
// Saudi work week starts on Sunday.
const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];

export function ProfileTab() {
  const { data } = useApi<Profile>("/workspace/profile");
  if (!data)
    return (
      <Card className="p-6">
        <div className="grid gap-4 sm:grid-cols-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-16" />
          ))}
        </div>
      </Card>
    );
  return <ProfileForm initial={data} />;
}

function ProfileForm({ initial }: { initial: Profile }) {
  const t = useTranslations("workspace.profile");
  const tc = useTranslations("common");
  const canEdit = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const [form, setForm] = React.useState<Profile>(initial);
  const [saving, setSaving] = React.useState(false);
  const [locText, setLocText] = React.useState(initial.locations.join("، "));
  const locale = useLocale();
  const tm = useTranslations("magicFill");
  // Magic fill: what it changed (highlighted until saved), the form before it (undo), found products.
  const [filled, setFilled] = React.useState<Set<string>>(new Set());
  const [applied, setApplied] = React.useState<number | null>(null);
  const [before, setBefore] = React.useState<{ form: Profile; locText: string } | null>(null);
  const [products, setProducts] = React.useState<MagicProduct[]>([]);
  const [picked, setPicked] = React.useState<Set<number>>(new Set());
  const hl = (k: string) => (filled.has(k) ? FILLED : undefined);
  const hint = (k: string, normal?: string) => (filled.has(k) ? tm("filledHint") : normal);

  function onMagic(r: MagicResult) {
    const current: FillTarget = { ...form, locations: locText.split(/[,،\n]/).map((s) => s.trim()).filter(Boolean) };
    const { next, changed } = applyMagic(current, r.fields);
    setBefore((b) => b ?? { form, locText });
    setForm({ ...form, ...next, locations: next.locations });
    if (changed.includes("locations")) setLocText(joinList(next.locations, locale));
    setFilled(new Set([...filled, ...changed]));
    setProducts(r.products);
    setPicked(new Set(r.products.map((_, i) => i)));
    setApplied(changed.length + r.products.length);
  }

  function undoMagic() {
    if (before) {
      setForm(before.form);
      setLocText(before.locText);
    }
    setBefore(null);
    setFilled(new Set());
    setProducts([]);
    setPicked(new Set());
    setApplied(null);
  }

  const set = <K extends keyof Profile>(k: K, v: Profile[K]) => setForm((f) => ({ ...f, [k]: v }));
  const setDay = (day: string, v: [string, string] | null) => set("hours", { ...form.hours, [day]: v });

  async function save() {
    setSaving(true);
    try {
      const locations = locText.split(/[,،\n]/).map((s) => s.trim()).filter(Boolean);
      const saved = await api<Profile>("/workspace/profile", { method: "PUT", body: { ...form, locations } });
      const items = productsToSave(products, picked);
      const added = items.length ? await api<{ created: number }>("/workspace/products/bulk", { method: "POST", body: { items } }) : null;
      if (saved.phone_region && saved.phone_region !== initial.phone_region) setPhoneRegion(saved.phone_region);
      setForm(saved);
      setFilled(new Set());
      setBefore(null);
      setProducts([]);
      setPicked(new Set());
      setApplied(null);
      toast(added && added.created > 0 ? tm("savedWithProducts", { n: added.created }) : tc("saved"));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {canEdit && <MagicFill onResult={onMagic} onUndo={undoMagic} applied={applied} />}
      <Card>
        <CardHeader>
          <CardTitle>{t("basics")}</CardTitle>
          <CardDescription>{t("basicsHint")}</CardDescription>
        </CardHeader>
        <CardContent>
          <fieldset disabled={!canEdit} className="grid gap-4 sm:grid-cols-2">
            <Field label={t("name")} htmlFor="p-name" hint={hint("name")}>
              <Input id="p-name" className={hl("name")} value={form.name} onChange={(e) => set("name", e.target.value)} maxLength={200} />
            </Field>
            <Field label={t("sector")} htmlFor="p-sector">
              <Select id="p-sector" value={SECTORS.includes(form.sector) ? form.sector : form.sector ? "other" : ""} onChange={(e) => set("sector", e.target.value)}>
                <option value="">{t("sectorPick")}</option>
                {SECTORS.map((s) => (
                  <option key={s} value={s}>
                    {t(`sectors.${s}`)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("description")} htmlFor="p-desc" hint={hint("description", t("descriptionHint"))} className="sm:col-span-2">
              <Textarea id="p-desc" className={hl("description")} value={form.description} onChange={(e) => set("description", e.target.value)} maxLength={5000} />
            </Field>
            <Field label={t("tone")} htmlFor="p-tone" hint={hint("tone", t("toneHint"))}>
              <Input id="p-tone" className={hl("tone")} value={form.tone} onChange={(e) => set("tone", e.target.value)} maxLength={200} />
            </Field>
            <Field label={t("phone")} htmlFor="p-phone" hint={hint("phone")}>
              <PhoneInput id="p-phone" className={hl("phone")} value={form.phone} onChange={(v) => set("phone", v)} />
            </Field>
            <Field label={t("phoneRegion")} htmlFor="p-region" hint={t("phoneRegionHint")}>
              <Select id="p-region" value={form.phone_region || "SA"} onChange={(e) => set("phone_region", e.target.value)}>
                {regionOptions(form.phone_region, locale).map((o) => (
                  <option key={o.code} value={o.code}>
                    {o.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("website")} htmlFor="p-web" hint={hint("website")}>
              <Input id="p-web" className={hl("website")} dir="ltr" inputMode="url" placeholder="https://" value={form.website} onChange={(e) => set("website", e.target.value)} />
            </Field>
            <Field label={t("locations")} htmlFor="p-loc" hint={hint("locations", t("locationsHint"))}>
              <Input id="p-loc" className={hl("locations")} value={locText} onChange={(e) => setLocText(e.target.value)} />
            </Field>
          </fieldset>
          {products.length > 0 && (
            <div className="mt-5 border-t border-[var(--border)] pt-5">
              <MagicProducts products={products} picked={picked} onToggle={(i) => setPicked((p) => { const n = new Set(p); if (n.has(i)) n.delete(i); else n.add(i); return n; })} />
            </div>
          )}
        </CardContent>
      </Card>

      <Card className={cn(filled.has("hours") && "ring-2 ring-[var(--ring)]/40")}>
        <CardHeader>
          <CardTitle>{t("hours")}</CardTitle>
          <CardDescription>{filled.has("hours") ? tm("filledHint") : t("hoursHint")}</CardDescription>
        </CardHeader>
        <CardContent>
          <fieldset disabled={!canEdit} className="flex flex-col divide-y divide-[var(--border)]">
            {DAYS.map((d) => {
              const v = form.hours[d] ?? null;
              return (
                <div key={d} className="flex flex-wrap items-center gap-3 py-2.5">
                  <Switch checked={!!v} onChange={(on) => setDay(d, on ? ["09:00", "17:00"] : null)} label={t(`days.${d}`)} disabled={!canEdit} />
                  <span className="w-20 text-sm font-medium">{t(`days.${d}`)}</span>
                  {v ? (
                    <div className="flex items-center gap-2" dir="ltr">
                      <Input type="time" className="h-9 w-36" value={v[0]} onChange={(e) => setDay(d, [e.target.value, v[1]])} aria-label={t("opens")} />
                      <span className="text-subtle">–</span>
                      <Input type="time" className="h-9 w-36" value={v[1]} onChange={(e) => setDay(d, [v[0], e.target.value])} aria-label={t("closes")} />
                    </div>
                  ) : (
                    <span className="text-sm text-subtle">{t("closed")}</span>
                  )}
                </div>
              );
            })}
          </fieldset>
        </CardContent>
      </Card>

      {canEdit && (
        <div className="sticky bottom-4 z-10 flex justify-end">
          <Button size="lg" onClick={save} loading={saving} className="shadow-card">
            {tc("save")}
          </Button>
        </div>
      )}
    </div>
  );
}

/** The phone countries the app reads (plus the saved one), named in the screen's language with "+code". */
function regionOptions(current: string | undefined, locale: string) {
  const codes = Object.keys(REGIONS);
  if (current && !codes.includes(current)) codes.push(current);
  let names: Intl.DisplayNames | null = null;
  try {
    names = new Intl.DisplayNames([locale], { type: "region" });
  } catch {
    names = null;
  }
  return codes.map((code) => {
    const cc = REGIONS[code]?.cc;
    const name = names?.of(code) ?? code;
    return { code, label: cc ? `${name} (+${cc})` : name };
  });
}
