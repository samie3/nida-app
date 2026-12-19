"use client";
import { useTranslations } from "next-intl";
import * as React from "react";
import { AuthCard } from "@/components/auth-card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { useRouter } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";

/** First-run screen: creates the platform owner + first company. Disabled once any user exists. */
export default function SetupPage() {
  const t = useTranslations("auth");
  const router = useRouter();
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    api<{ needs_setup: boolean }>("/auth/status")
      .then((s) => !s.needs_setup && router.replace("/login"))
      .catch(() => null);
  }, [router]);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get("password") !== f.get("confirm")) return setError(t("errors.password_mismatch"));
    setBusy(true);
    setError(null);
    try {
      await api("/auth/setup", {
        method: "POST",
        body: {
          org_name: f.get("org_name"),
          full_name: f.get("full_name"),
          email: f.get("email"),
          password: f.get("password"),
        },
      });
      router.replace("/");
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : "error";
      setError(t.has(`errors.${code}`) ? t(`errors.${code}`) : t("errors.generic"));
      setBusy(false);
    }
  }

  return (
    <AuthCard title={t("setupTitle")} subtitle={t("setupSubtitle")}>
      <form onSubmit={onSubmit} className="flex flex-col gap-4">
        <Field label={t("orgName")} htmlFor="org_name" hint={t("orgNameHint")}>
          <Input id="org_name" name="org_name" required maxLength={200} />
        </Field>
        <Field label={t("fullName")} htmlFor="full_name">
          <Input id="full_name" name="full_name" required maxLength={200} autoComplete="name" />
        </Field>
        <Field label={t("email")} htmlFor="email">
          <Input id="email" name="email" type="email" required autoComplete="email" dir="ltr" />
        </Field>
        <Field label={t("password")} htmlFor="password" hint={t("passwordHint")}>
          <Input id="password" name="password" type="password" required minLength={10} autoComplete="new-password" dir="ltr" />
        </Field>
        <Field label={t("confirmPassword")} htmlFor="confirm">
          <Input id="confirm" name="confirm" type="password" required minLength={10} autoComplete="new-password" dir="ltr" />
        </Field>
        {error && (
          <p role="alert" className="rounded-xl bg-danger-soft px-3 py-2 text-sm text-danger animate-fade-in">
            {error}
          </p>
        )}
        <Button type="submit" size="lg" loading={busy} className="mt-2">
          {t("createAccount")}
        </Button>
      </form>
    </AuthCard>
  );
}
