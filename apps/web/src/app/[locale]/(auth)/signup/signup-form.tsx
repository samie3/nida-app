"use client";
import { Check, Eye, EyeOff } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { ALL_SECTORS } from "@/components/site/sectors";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/input";
import { Link, useRouter } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";

const MIN_PASSWORD = 10;

export function SignupForm() {
  const t = useTranslations("signup");
  const ta = useTranslations("auth");
  const to = useTranslations("onboarding.sectors");
  const locale = useLocale();
  const router = useRouter();
  const params = useSearchParams();
  const preSector = params.get("sector") ?? "";
  const plan = params.get("plan");
  const [show, setShow] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [fieldErr, setFieldErr] = React.useState<Record<string, string>>({});

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const errs: Record<string, string> = {};
    if (!String(f.get("org_name") ?? "").trim()) errs.org_name = ta("errors.invalid_input");
    if (!String(f.get("full_name") ?? "").trim()) errs.full_name = ta("errors.invalid_input");
    if (!/^\S+@\S+\.\S+$/.test(String(f.get("email") ?? ""))) errs.email = ta("errors.invalid_input");
    if (String(f.get("password") ?? "").length < MIN_PASSWORD) errs.password = ta("errors.weak_password");
    if (!f.get("accept_terms")) errs.terms = ta("errors.terms_required");
    setFieldErr(errs);
    if (Object.keys(errs).length) return;
    setBusy(true);
    setError(null);
    try {
      await api("/auth/signup", {
        method: "POST",
        body: {
          org_name: f.get("org_name"),
          full_name: f.get("full_name"),
          email: f.get("email"),
          password: f.get("password"),
          sector: f.get("sector") || "",
          locale,
          accept_terms: true,
          website: f.get("website") ?? "",
        },
      });
      router.replace("/onboarding");
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : "generic";
      setError(ta.has(`errors.${code}`) ? ta(`errors.${code}`) : ta("errors.generic"));
      setBusy(false);
    }
  }

  return (
    <div className="grid w-full max-w-4xl items-center gap-10 lg:grid-cols-[1fr_440px]">
      <div className="hidden flex-col gap-6 lg:flex animate-fade-in">
        <h1 className="text-balance text-4xl font-semibold tracking-tight">{t("title")}</h1>
        <p className="text-lg text-muted">{t("subtitle")}</p>
        <ul className="flex flex-col gap-3">
          {(["perks1", "perks2", "perks3"] as const).map((k) => (
            <li key={k} className="flex items-center gap-3">
              <span className="flex size-7 items-center justify-center rounded-full bg-success-soft text-success">
                <Check className="size-4" aria-hidden />
              </span>
              {t(k)}
            </li>
          ))}
        </ul>
      </div>
      <Card className="w-full p-6 sm:p-8 animate-slide-up">
        <div className="mb-6 flex flex-col items-center gap-3 text-center lg:hidden">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/icon.svg" alt="" className="size-12 rounded-2xl shadow-card" />
          <div className="flex flex-col gap-1">
            <h2 className="text-2xl font-semibold tracking-tight">{t("title")}</h2>
            <p className="text-sm text-muted">{t("subtitle")}</p>
          </div>
        </div>
        {plan && <p className="mb-4 rounded-xl bg-accent-soft px-3 py-2 text-sm text-accent">{t("planNote", { plan })}</p>}
        <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
          <Field label={t("orgName")} htmlFor="org_name" error={fieldErr.org_name}>
            <Input id="org_name" name="org_name" autoComplete="organization" required maxLength={200} aria-invalid={!!fieldErr.org_name} />
          </Field>
          <Field label={t("fullName")} htmlFor="full_name" error={fieldErr.full_name}>
            <Input id="full_name" name="full_name" autoComplete="name" required maxLength={200} aria-invalid={!!fieldErr.full_name} />
          </Field>
          <Field label={t("email")} htmlFor="email" error={fieldErr.email}>
            <Input id="email" name="email" type="email" dir="ltr" autoComplete="email" inputMode="email" required aria-invalid={!!fieldErr.email} />
          </Field>
          <Field label={t("password")} htmlFor="password" hint={t("passwordHint")} error={fieldErr.password}>
            <div className="relative">
              <Input
                id="password"
                name="password"
                type={show ? "text" : "password"}
                dir="ltr"
                autoComplete="new-password"
                minLength={MIN_PASSWORD}
                required
                className="pe-11"
                aria-invalid={!!fieldErr.password}
              />
              <button
                type="button"
                onClick={() => setShow((s) => !s)}
                aria-label={show ? t("hide") : t("show")}
                className="absolute inset-y-0 end-0 flex items-center px-3 text-muted hover:text-fg"
              >
                {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
              </button>
            </div>
          </Field>
          <Field label={t("sector")} htmlFor="sector" hint={t("sectorHint")}>
            <Select id="sector" name="sector" defaultValue={ALL_SECTORS.includes(preSector as never) ? preSector : ""}>
              <option value="">{t("choose")}</option>
              {ALL_SECTORS.map((s) => (
                <option key={s} value={s}>
                  {to(s)}
                </option>
              ))}
            </Select>
          </Field>
          <input type="text" name="website" tabIndex={-1} autoComplete="off" className="hidden" aria-hidden />
          <label className="flex items-start gap-3 text-sm text-muted">
            <input type="checkbox" name="accept_terms" className="mt-1 size-4 shrink-0 accent-[var(--accent)]" />
            <span>{t("terms")}</span>
          </label>
          {fieldErr.terms && (
            <p className="-mt-2 text-xs text-danger" role="alert">
              {fieldErr.terms}
            </p>
          )}
          {error && (
            <p role="alert" className="rounded-xl bg-danger-soft px-3 py-2 text-sm text-danger animate-fade-in">
              {error}
            </p>
          )}
          <Button type="submit" size="lg" loading={busy} className="mt-1">
            {t("submit")}
          </Button>
        </form>
        <p className="mt-6 text-center text-sm text-muted">
          {t("haveAccount")}{" "}
          <Link href="/login" className="font-semibold text-accent hover:underline">
            {t("signIn")}
          </Link>
        </p>
      </Card>
    </div>
  );
}
