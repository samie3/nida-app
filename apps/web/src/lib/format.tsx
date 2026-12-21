"use client";
import { useLocale } from "next-intl";
import * as React from "react";

/** Locale-aware formatting helpers (Arabic digits in Arabic, Hijri dates on request). */
export function useFormat() {
  const locale = useLocale();
  return React.useMemo(() => {
    const tag = locale === "ar" ? "ar-SA" : "en-GB";
    const num = new Intl.NumberFormat(tag);
    const pct = new Intl.NumberFormat(tag, { style: "percent", maximumFractionDigits: 0 });
    const sar = new Intl.NumberFormat(tag, { style: "currency", currency: "SAR", minimumFractionDigits: 0, maximumFractionDigits: 2 });
    const date = new Intl.DateTimeFormat(tag, {
      dateStyle: "medium",
      timeZone: "Asia/Riyadh",
      calendar: "gregory",
    });
    const dateTime = new Intl.DateTimeFormat(tag, {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "Asia/Riyadh",
      calendar: "gregory",
    });
    const hijri = new Intl.DateTimeFormat(`${tag}-u-ca-islamic-umalqura`, {
      dateStyle: "medium",
      timeZone: "Asia/Riyadh",
    });
    const rel = new Intl.RelativeTimeFormat(tag, { numeric: "auto" });
    return {
      number: (n: number) => num.format(n),
      /** "a, b, c" in English, "a، b، c" in Arabic. */
      list: (items: string[]) => items.join(locale === "ar" ? "، " : ", "),
      percent: (ratio: number) => pct.format(ratio),
      sar: (v: string | number | null | undefined) => (v === null || v === undefined || v === "" ? "—" : sar.format(Number(v))),
      date: (iso: string) => date.format(new Date(iso)),
      dateTime: (iso: string) => dateTime.format(new Date(iso)),
      hijri: (iso: string) => hijri.format(new Date(iso)),
      ago: (iso: string) => {
        const s = (new Date(iso).getTime() - Date.now()) / 1000;
        const abs = Math.abs(s);
        if (abs < 60) return rel.format(Math.round(s), "second");
        if (abs < 3600) return rel.format(Math.round(s / 60), "minute");
        if (abs < 86400) return rel.format(Math.round(s / 3600), "hour");
        return rel.format(Math.round(s / 86400), "day");
      },
    };
  }, [locale]);
}

/** Show phone numbers left-to-right even inside Arabic text. */
export function Phone({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-subtle">—</span>;
  return (
    <span dir="ltr" className="tabular">
      {value}
    </span>
  );
}
