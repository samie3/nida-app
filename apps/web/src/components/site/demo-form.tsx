"use client";
import { CheckCircle2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { PhoneInput } from "@/components/ui/phone-input";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { SITE_SECTORS } from "./sectors";

export function DemoForm() {
  const t = useTranslations("site");
  const locale = useLocale();
  const [busy, setBusy] = React.useState(false);
  const [sent, setSent] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const email = String(f.get("email") || "").trim();
    const phone = String(f.get("phone") || "").trim();
    if (!email && !phone) return setError(t("demo.contactRequired"));
    setBusy(true);
    setError(null);
    try {
      await api("/public/demo", {
        method: "POST",
        body: {
          name: f.get("name"),
          company: f.get("company"),
          email: email || null,
          phone,
          sector: f.get("sector"),
          message: f.get("message"),
          website: f.get("website"),
          locale,
        },
      });
      setSent(true);
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : "";
      setError(code === "rate_limited" ? t("demo.rateLimited") : code === "contact_required" ? t("demo.contactRequired") : t("demo.error"));
    } finally {
      setBusy(false);
    }
  }

  if (sent)
    return (
      <div className="flex flex-col items-center gap-3 py-12 text-center animate-fade-in" role="status">
        <CheckCircle2 className="size-12 text-success" />
        <p className="text-xl font-semibold">{t("demo.sent")}</p>
        <p className="text-muted">{t("demo.sentBody")}</p>
      </div>
    );

  return (
    <form onSubmit={onSubmit} className="grid gap-4 sm:grid-cols-2" noValidate>
      <Field label={t("demo.name")} htmlFor="d-name">
        <Input id="d-name" name="name" required autoComplete="name" />
      </Field>
      <Field label={t("demo.company")} htmlFor="d-company">
        <Input id="d-company" name="company" autoComplete="organization" />
      </Field>
      <Field label={t("demo.email")} htmlFor="d-email">
        <Input id="d-email" name="email" type="email" dir="ltr" autoComplete="email" inputMode="email" />
      </Field>
      <Field label={t("demo.phone")} htmlFor="d-phone">
        <PhoneInput id="d-phone" name="phone" placeholder="05xxxxxxxx" />
      </Field>
      <Field label={t("demo.sector")} htmlFor="d-sector" className="sm:col-span-2">
        <Select id="d-sector" name="sector" defaultValue="">
          <option value="">{t("demo.choose")}</option>
          {SITE_SECTORS.map((s) => (
            <option key={s} value={s}>
              {t(`sector.${s}.name`)}
            </option>
          ))}
          <option value="general">{t("demo.general")}</option>
        </Select>
      </Field>
      <Field label={t("demo.message")} htmlFor="d-message" className="sm:col-span-2">
        <Textarea id="d-message" name="message" rows={3} />
      </Field>
      {/* Honeypot for bots: hidden from people and screen readers. */}
      <input type="text" name="website" tabIndex={-1} autoComplete="off" className="hidden" aria-hidden />
      {error && (
        <p role="alert" className="rounded-xl bg-danger-soft px-3 py-2 text-sm text-danger sm:col-span-2">
          {error}
        </p>
      )}
      <div className="flex flex-col gap-2 sm:col-span-2">
        <Button type="submit" size="lg" loading={busy}>
          {t("demo.send")}
        </Button>
        <p className="text-center text-xs text-subtle">{t("demo.privacy")}</p>
      </div>
    </form>
  );
}
