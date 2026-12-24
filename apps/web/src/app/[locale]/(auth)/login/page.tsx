"use client";
import { useTranslations } from "next-intl";
import * as React from "react";
import { AuthCard } from "@/components/auth-card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Link, useRouter } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";

export default function LoginPage() {
  const t = useTranslations("auth");
  const router = useRouter();
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [needsSetup, setNeedsSetup] = React.useState(false);

  React.useEffect(() => {
    api<{ needs_setup: boolean }>("/auth/status")
      .then((s) => setNeedsSetup(s.needs_setup))
      .catch(() => null);
  }, []);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await api("/auth/login", { method: "POST", body: { email: form.get("email"), password: form.get("password") } });
      router.replace("/");
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : "error";
      setError(t.has(`errors.${code}`) ? t(`errors.${code}`) : t("errors.generic"));
      setBusy(false);
    }
  }

  return (
    <AuthCard title={t("loginTitle")} subtitle={t("loginSubtitle")}>
      {needsSetup && (
        <div className="mb-5 rounded-xl border border-accent/20 bg-accent-soft p-3.5 text-sm text-accent animate-fade-in">
          {t("firstRun")}{" "}
          <Link href="/setup" className="font-semibold underline underline-offset-4">
            {t("firstRunLink")}
          </Link>
        </div>
      )}
      <form onSubmit={onSubmit} className="flex flex-col gap-4">
        <Field label={t("email")} htmlFor="email">
          <Input id="email" name="email" type="email" autoComplete="email" required dir="ltr" inputMode="email" />
        </Field>
        <Field label={t("password")} htmlFor="password">
          <Input id="password" name="password" type="password" autoComplete="current-password" required dir="ltr" />
        </Field>
        {error && (
          <p role="alert" className="rounded-lg border border-danger/20 bg-danger-soft px-3 py-2 text-sm text-danger animate-fade-in">
            {error}
          </p>
        )}
        <Button type="submit" size="lg" loading={busy} className="mt-1 w-full">
          {t("signIn")}
        </Button>
      </form>
      <p className="mt-6 border-t border-border pt-5 text-center text-sm text-muted">
        {t("noAccount")}{" "}
        <Link href="/signup" className="font-semibold text-accent hover:underline">
          {t("startFree")}
        </Link>
      </p>
    </AuthCard>
  );
}
