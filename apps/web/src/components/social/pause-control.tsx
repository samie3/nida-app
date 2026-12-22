"use client";
import { CirclePause, CirclePlay } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import type { SocialSettings } from "@/lib/social";

/** One click stops every automatic reply and comment. Agents can pause; only admins resume. */
export function PauseControl({ settings, onChange }: { settings: SocialSettings; onChange: () => void }) {
  const t = useTranslations("social.pause");
  const canPause = useCan("agent");
  const canResume = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const [busy, setBusy] = React.useState(false);
  const paused = settings.paused;
  if (paused ? !canResume : !canPause) return null;
  return (
    <Button
      variant={paused ? "primary" : "danger-soft"}
      loading={busy}
      data-tip={paused ? undefined : t("pauseTip")}
      onClick={async () => {
        setBusy(true);
        try {
          await api("/social/pause", { method: "POST", body: { paused: !paused } });
          toast(paused ? t("resumedToast") : t("pausedToast"));
          onChange();
        } catch (e) {
          toast(errorText(e), "error");
        } finally {
          setBusy(false);
        }
      }}
    >
      {paused ? <CirclePlay /> : <CirclePause />}
      {paused ? t("resume") : t("pause")}
    </Button>
  );
}
