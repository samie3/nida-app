"use client";
import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { AuthCard } from "@/components/auth-card";
import { buttonVariants } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";

type State = "checking" | "ok" | "invalid" | "expired" | "missing";

function Verify() {
  const t = useTranslations("verify");
  const token = useSearchParams().get("token");
  const [state, setState] = React.useState<State>(token ? "checking" : "missing");
  const ran = React.useRef(false);

  React.useEffect(() => {
    if (!token || ran.current) return;
    ran.current = true; // one-time token: never post it twice (React strict mode runs effects twice)
    api("/auth/verify-email", { method: "POST", body: { token } })
      .then(() => setState("ok"))
      .catch((e) => setState(e instanceof ApiError && e.detail === "token_expired" ? "expired" : "invalid"));
  }, [token]);

  const ok = state === "ok";
  const Icon = state === "checking" ? Loader2 : ok ? CheckCircle2 : XCircle;
  const title = state === "checking" ? t("checking") : ok ? t("ok") : state === "expired" ? t("expired") : state === "missing" ? t("missing") : t("invalid");
  return (
    <AuthCard title={t("title")} subtitle="">
      <div className="flex flex-col items-center gap-4 text-center" role="status" aria-live="polite">
        <Icon className={`size-12 ${state === "checking" ? "animate-spin text-muted" : ok ? "text-success" : "text-danger"}`} aria-hidden />
        <p className="text-lg font-semibold">{title}</p>
        {state !== "checking" && <p className="text-sm text-muted">{ok ? t("okBody") : t("failBody")}</p>}
        {state !== "checking" && (
          <Link href={ok ? "/onboarding" : "/login"} className={`${buttonVariants({ size: "lg" })} mt-2 w-full`}>
            {t("continue")}
          </Link>
        )}
      </div>
    </AuthCard>
  );
}

export default function VerifyEmailPage() {
  return (
    <React.Suspense>
      <Verify />
    </React.Suspense>
  );
}
