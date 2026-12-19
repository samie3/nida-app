"use client";
import { RefreshCw } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { StatusDot, type Health } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";

type Ready = { status: string; checks: Record<string, string> };

/** Public system-status page: web, API, database, pgvector and Redis. */
export default function HealthPage() {
  const t = useTranslations("health");
  const [ready, setReady] = React.useState<Ready | null>(null);
  const [apiDown, setApiDown] = React.useState(false);
  const [busy, setBusy] = React.useState(true);

  const check = React.useCallback(() => {
    setBusy(true);
    api<Ready>("/health/ready")
      .then((r) => (setReady(r), setApiDown(false)))
      .catch(() => (setReady(null), setApiDown(true)))
      .finally(() => setBusy(false));
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- initial check
  React.useEffect(check, [check]);

  const rows: { key: string; status: Health }[] = [
    { key: "web", status: "green" },
    { key: "api", status: busy && !ready ? "unknown" : apiDown ? "red" : "green" },
    ...["database", "pgvector", "redis"].map((k) => ({
      key: k,
      status: (!ready ? (busy ? "unknown" : "red") : ready.checks[k] === "ok" ? "green" : "red") as Health,
    })),
  ];
  const allOk = rows.every((r) => r.status === "green");

  return (
    <div className="mx-auto flex min-h-dvh max-w-lg flex-col justify-center gap-6 px-4 py-10">
      <div className="flex flex-col gap-1 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{t("title")}</h1>
        <p className="text-sm text-muted">{busy ? t("checking") : allOk ? t("allGood") : t("someDown")}</p>
      </div>
      <Card className="divide-y divide-[var(--border)] animate-slide-up">
        {rows.map((r) => (
          <div key={r.key} className="flex items-center justify-between px-5 py-4">
            <span className="text-sm font-medium">{t(`items.${r.key}`)}</span>
            <StatusDot status={r.status} label={t(`status.${r.status}`)} />
          </div>
        ))}
      </Card>
      <Button variant="secondary" onClick={check} loading={busy} className="self-center">
        {!busy && <RefreshCw />} {t("recheck")}
      </Button>
    </div>
  );
}
