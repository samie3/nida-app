"use client";
import { Check, Sparkles } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { formatSar, planDescription, planName, priceFor, type Interval, type Plan } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Monthly / yearly switch (segmented control). */
export function IntervalToggle({ value, onChange }: { value: Interval; onChange: (v: Interval) => void }) {
  const t = useTranslations("site.pricing");
  return (
    <div role="radiogroup" aria-label={t("title")} className="material inline-flex items-center gap-1 rounded-2xl p-1">
      {(["month", "year"] as const).map((v) => (
        <button
          key={v}
          role="radio"
          aria-checked={value === v}
          onClick={() => onChange(v)}
          className={cn(
            "flex items-center gap-2 rounded-xl px-4 py-2 text-sm transition-all",
            value === v ? "bg-surface-solid font-medium text-fg shadow-sm" : "text-muted hover:text-fg",
          )}
        >
          {t(v === "month" ? "monthly" : "yearly")}
          {v === "year" && (
            <span className="rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success">{t("save")}</span>
          )}
        </button>
      ))}
    </div>
  );
}

/** Plan cards used by the public pricing page and the in-app billing screen. */
export function PlanGrid({
  plans,
  interval,
  action,
  highlight,
}: {
  plans: Plan[];
  interval: Interval;
  action: (p: Plan) => React.ReactNode;
  highlight?: string | null;
}) {
  const t = useTranslations("site.pricing");
  const locale = useLocale();
  const n = (v: number) => new Intl.NumberFormat(locale === "ar" ? "ar-SA" : "en-SA").format(v);
  return (
    <div className={cn("grid gap-4 sm:grid-cols-2", plans.length >= 4 ? "lg:grid-cols-4" : "lg:grid-cols-3")}>
      {plans.map((p) => {
        const price = priceFor(p, interval);
        const featured = highlight ? highlight === p.code : p.is_featured;
        return (
          <div
            key={p.code}
            className={cn(
              "material relative flex flex-col gap-5 rounded-[1.75rem] p-6 shadow-card transition hover:-translate-y-0.5",
              featured && "ring-2 ring-accent",
            )}
          >
            {p.is_featured && (
              <span className="absolute -top-3 start-6 inline-flex items-center gap-1 rounded-full bg-brand-gradient px-3 py-1 text-xs font-medium text-white shadow">
                <Sparkles className="size-3" />
                {t("popular")}
              </span>
            )}
            <div className="flex flex-col gap-1.5">
              <h3 className="text-lg font-semibold">{planName(p, locale)}</h3>
              <p className="min-h-10 text-sm text-muted">{planDescription(p, locale)}</p>
            </div>
            <div className="flex items-baseline gap-1.5">
              {price === null ? (
                <span className="text-3xl font-semibold tracking-tight">{t("custom")}</span>
              ) : (
                <>
                  <span className="text-4xl font-semibold tracking-tight tabular">{formatSar(price, locale)}</span>
                  <span className="text-sm text-muted">
                    {locale === "ar" ? "ر.س" : "SAR"} {t(interval === "year" ? "perYear" : "perMonth")}
                  </span>
                </>
              )}
            </div>
            {action(p)}
            <ul className="flex flex-col gap-2.5 text-sm">
              <Li>{p.minutes === null ? t("unlimitedMinutes") : t("minutes", { n: n(p.minutes) })}</Li>
              <Li>{p.lines === null ? t("unlimitedLines") : p.lines === 1 ? t("oneLine") : t("lines", { count: p.lines, n: n(p.lines) })}</Li>
              <Li>{p.seats === null ? t("unlimitedSeats") : t("seats", { count: p.seats, n: n(p.seats) })}</Li>
              {p.features.map((f) => (t.has(`feature.${f}`) ? <Li key={f}>{t(`feature.${f}`)}</Li> : null))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

function Li({ children }: { children: React.ReactNode }) {
  return (
    <li className="flex items-start gap-2.5">
      <Check className="mt-0.5 size-4 shrink-0 text-success" />
      <span>{children}</span>
    </li>
  );
}
