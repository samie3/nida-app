"use client";
import { OctagonX, Play } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { OrgCallStatus } from "./types";

/**
 * The big red button. First tap arms it (3 s), second tap stops everything:
 * live calls end, campaigns pause, incoming calls are rejected. Admins can resume.
 */
export function StopAllButton({
  status,
  onChange,
  className,
}: {
  status: OrgCallStatus | null | undefined;
  onChange: () => void;
  className?: string;
}) {
  const t = useTranslations("home");
  const canEdit = useCan("agent");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const f = useFormat();
  const [armed, setArmed] = React.useState(false);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    if (!armed) return;
    const id = setTimeout(() => setArmed(false), 3000);
    return () => clearTimeout(id);
  }, [armed]);

  if (status?.paused) {
    return (
      <Button
        variant="secondary"
        size="lg"
        className={className}
        disabled={!canAdmin}
        loading={busy}
        title={t("stopped")}
        onClick={async () => {
          setBusy(true);
          try {
            await api("/calls/resume", { method: "POST" });
            toast(t("resumed"));
            onChange();
          } catch (e) {
            toast(errorText(e), "error");
          } finally {
            setBusy(false);
          }
        }}
      >
        <Play /> {t("resume")}
      </Button>
    );
  }

  return (
    <Button
      variant={armed ? "danger" : "danger-soft"}
      size="lg"
      className={cn(armed && "animate-pulse", className)}
      disabled={!canEdit || !status}
      loading={busy}
      title={t("stopAllHint")}
      aria-describedby="stop-all-hint"
      onClick={async () => {
        if (!armed) return setArmed(true);
        setBusy(true);
        try {
          const r = await api<{ calls_ended: number; campaigns_paused: number }>("/calls/stop-all", { method: "POST" });
          toast(t("stoppedToast", { calls: f.number(r.calls_ended), campaigns: f.number(r.campaigns_paused) }));
          onChange();
        } catch (e) {
          toast(errorText(e), "error");
        } finally {
          setBusy(false);
          setArmed(false);
        }
      }}
    >
      <OctagonX /> {armed ? t("stopAllConfirm") : t("stopAll")}
      <span id="stop-all-hint" className="sr-only">
        {t("stopAllHint")}
      </span>
    </Button>
  );
}
