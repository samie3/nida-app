"use client";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { PhoneInput } from "@/components/ui/phone-input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useApi } from "@/lib/use-api";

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

  const set = <K extends keyof Profile>(k: K, v: Profile[K]) => setForm((f) => ({ ...f, [k]: v }));
  const setDay = (day: string, v: [string, string] | null) => set("hours", { ...form.hours, [day]: v });

  async function save() {
    setSaving(true);
    try {
      const locations = locText.split(/[,،\n]/).map((s) => s.trim()).filter(Boolean);
      const saved = await api<Profile>("/workspace/profile", { method: "PUT", body: { ...form, locations } });
      setForm(saved);
      toast(tc("saved"));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>{t("basics")}</CardTitle>
          <CardDescription>{t("basicsHint")}</CardDescription>
        </CardHeader>
        <CardContent>
          <fieldset disabled={!canEdit} className="grid gap-4 sm:grid-cols-2">
            <Field label={t("name")} htmlFor="p-name">
              <Input id="p-name" value={form.name} onChange={(e) => set("name", e.target.value)} maxLength={200} />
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
            <Field label={t("description")} htmlFor="p-desc" hint={t("descriptionHint")} className="sm:col-span-2">
              <Textarea id="p-desc" value={form.description} onChange={(e) => set("description", e.target.value)} maxLength={5000} />
            </Field>
            <Field label={t("tone")} htmlFor="p-tone" hint={t("toneHint")}>
              <Input id="p-tone" value={form.tone} onChange={(e) => set("tone", e.target.value)} maxLength={200} />
            </Field>
            <Field label={t("phone")} htmlFor="p-phone">
              <PhoneInput id="p-phone" value={form.phone} onChange={(v) => set("phone", v)} />
            </Field>
            <Field label={t("website")} htmlFor="p-web">
              <Input id="p-web" dir="ltr" inputMode="url" placeholder="https://" value={form.website} onChange={(e) => set("website", e.target.value)} />
            </Field>
            <Field label={t("locations")} htmlFor="p-loc" hint={t("locationsHint")}>
              <Input id="p-loc" value={locText} onChange={(e) => setLocText(e.target.value)} />
            </Field>
          </fieldset>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("hours")}</CardTitle>
          <CardDescription>{t("hoursHint")}</CardDescription>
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
