"use client";
import { CheckCircle2, Loader2, MailX, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import * as React from "react";
import { AuthCard } from "@/components/auth-card";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";

type Info = { company: string; unsubscribed: boolean };
type State = "loading" | "ask" | "done" | "invalid" | "error";

/** Public page linked from every email: one tap stops emails, SMS, WhatsApp and calls from this company. */
export default function UnsubscribePage() {
  const t = useTranslations("unsubscribe");
  const { token } = useParams<{ token: string }>();
  const [info, setInfo] = React.useState<Info | null>(null);
  const [state, setState] = React.useState<State>("loading");
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    let alive = true;
    api<Info>(`/public/unsubscribe/${encodeURIComponent(token)}`)
      .then((d) => {
        if (!alive) return;
        setInfo(d);
        setState(d.unsubscribed ? "done" : "ask");
      })
      .catch(() => alive && setState("invalid"));
    return () => {
      alive = false;
    };
  }, [token]);

  const confirm = async () => {
    setBusy(true);
    try {
      const d = await api<Info>(`/public/unsubscribe/${encodeURIComponent(token)}`, { method: "POST" });
      setInfo(d);
      setState("done");
    } catch {
      setState("error");
    } finally {
      setBusy(false);
    }
  };

  const company = info?.company ?? "";
  const Icon = state === "loading" ? Loader2 : state === "done" ? CheckCircle2 : state === "ask" ? MailX : XCircle;
  const tone = state === "loading" ? "animate-spin text-muted" : state === "done" ? "text-success" : state === "ask" ? "text-accent" : "text-danger";
  return (
    <AuthCard title={t("title")} subtitle="">
      <div className="flex flex-col items-center gap-4 text-center" role="status" aria-live="polite">
        <Icon className={`size-12 ${tone}`} aria-hidden />
        {state === "loading" && <p className="text-sm text-muted">{t("checking")}</p>}
        {state === "ask" && (
          <>
            <p className="text-lg font-semibold">{t("askTitle", { company })}</p>
            <p className="text-sm text-muted">{t("askBody")}</p>
            <Button size="lg" className="mt-2 w-full" onClick={confirm} loading={busy}>
              {t("confirm")}
            </Button>
          </>
        )}
        {state === "done" && (
          <>
            <p className="text-lg font-semibold">{t("doneTitle")}</p>
            <p className="text-sm text-muted">{t("doneBody", { company })}</p>
          </>
        )}
        {state === "invalid" && (
          <>
            <p className="text-lg font-semibold">{t("invalidTitle")}</p>
            <p className="text-sm text-muted">{t("invalidBody")}</p>
          </>
        )}
        {state === "error" && (
          <>
            <p className="text-lg font-semibold">{t("errorTitle")}</p>
            <Button variant="secondary" className="mt-2 w-full" onClick={confirm} loading={busy}>
              {t("retry")}
            </Button>
          </>
        )}
      </div>
    </AuthCard>
  );
}
