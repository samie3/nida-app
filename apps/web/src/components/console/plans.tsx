"use client";
import { Star } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { formatSar, planName } from "@/lib/billing";
import { useApi } from "@/lib/use-api";
import { LoadError, RowsSkeleton } from "./shared";
import type { AdminPlan } from "./types";

/** Price list editor. Prices are typed in SAR and stored in halalas; blank price = "contact sales". */
export function PlansTab() {
  const { data, error, reload, setData } = useApi<AdminPlan[]>("/platform/plans");
  if (error) return <LoadError onRetry={reload} />;
  if (!data) return <RowsSkeleton rows={4} />;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {data.map((p) => (
        <PlanCard key={p.code} plan={p} onSaved={(np) => setData(data.map((x) => (x.code === np.code ? np : x)))} />
      ))}
    </div>
  );
}

function PlanCard({ plan, onSaved }: { plan: AdminPlan; onSaved: (p: AdminPlan) => void }) {
  const t = useTranslations("owner");
  const tb = useTranslations("billing");
  const te = useTranslations("errors");
  const locale = useLocale();
  const toast = useToast();
  const [flags, setFlags] = React.useState({ is_public: plan.is_public, is_active: plan.is_active, is_featured: plan.is_featured });
  const [busy, setBusy] = React.useState(false);
  const sar = (h: number | null) => (h === null ? "" : String(h / 100));

  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const money = (k: string) => {
      const v = String(f.get(k) ?? "").trim();
      return v === "" ? null : Math.round(Number(v) * 100);
    };
    const int = (k: string) => {
      const v = String(f.get(k) ?? "").trim();
      return v === "" ? null : Math.round(Number(v));
    };
    setBusy(true);
    try {
      const out = await api<AdminPlan>(`/platform/plans/${plan.code}`, {
        method: "PATCH",
        body: {
          name_ar: f.get("name_ar"),
          name_en: f.get("name_en"),
          price_monthly: money("price_monthly"),
          price_yearly: money("price_yearly"),
          minutes: int("minutes"),
          lines: int("lines"),
          seats: int("seats"),
          ...flags,
        },
      });
      onSaved(out);
      toast(t("planSaved"));
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : "generic";
      toast(te.has(code) ? te(code) : te("generic"), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="p-5 animate-slide-up">
      <form onSubmit={save} className="flex flex-col gap-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h3 className="text-lg font-semibold">{planName(plan, locale)}</h3>
            <code className="rounded bg-surface-muted px-1.5 text-xs text-muted" dir="ltr">{plan.code}</code>
            {plan.is_featured && <Star className="size-4 fill-warning text-warning" aria-label={t("featured")} />}
          </div>
          {plan.price_monthly !== null && (
            <Badge tone="accent">
              {formatSar(plan.price_monthly, locale)} {locale === "ar" ? "ر.س" : "SAR"}
            </Badge>
          )}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label={`${t("planName")} (AR)`} htmlFor={`${plan.code}-ar`}>
            <Input id={`${plan.code}-ar`} name="name_ar" defaultValue={plan.name_ar} dir="rtl" required maxLength={120} />
          </Field>
          <Field label={`${t("planName")} (EN)`} htmlFor={`${plan.code}-en`}>
            <Input id={`${plan.code}-en`} name="name_en" defaultValue={plan.name_en} dir="ltr" required maxLength={120} />
          </Field>
          <Field label={t("priceMonthly")} htmlFor={`${plan.code}-pm`} hint={t("blankUnlimited")}>
            <Input id={`${plan.code}-pm`} name="price_monthly" type="number" min={0} step="0.01" dir="ltr" defaultValue={sar(plan.price_monthly)} />
          </Field>
          <Field label={t("priceYearly")} htmlFor={`${plan.code}-py`}>
            <Input id={`${plan.code}-py`} name="price_yearly" type="number" min={0} step="0.01" dir="ltr" defaultValue={sar(plan.price_yearly)} />
          </Field>
        </div>
        <div className="grid grid-cols-3 gap-3">
          {(["minutes", "lines", "seats"] as const).map((m) => (
            <Field key={m} label={tb(m)} htmlFor={`${plan.code}-${m}`}>
              <Input
                id={`${plan.code}-${m}`}
                name={m}
                type="number"
                min={m === "seats" ? 1 : 0}
                dir="ltr"
                placeholder="∞"
                defaultValue={plan[m] ?? ""}
              />
            </Field>
          ))}
        </div>
        <div className="flex flex-wrap gap-x-6 gap-y-3">
          {(
            [
              ["is_public", t("public")],
              ["is_active", t("activePlan")],
              ["is_featured", t("featured")],
            ] as const
          ).map(([k, label]) => (
            <div key={k} className="flex items-center gap-2 text-sm">
              <Switch checked={flags[k]} onChange={(v) => setFlags((f) => ({ ...f, [k]: v }))} label={label} />
              {label}
            </div>
          ))}
        </div>
        <Button type="submit" loading={busy} className="self-end">
          {t("savePlan")}
        </Button>
      </form>
    </Card>
  );
}
