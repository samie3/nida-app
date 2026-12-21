"use client";
import { useTranslations } from "next-intl";
import { useFormat } from "@/lib/format";
import * as React from "react";
import type { Campaign } from "@/components/calls/types";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";

export const STATUS_TONE = { draft: "neutral", running: "success", paused: "warning", completed: "accent", stopped: "neutral", archived: "neutral" } as const;

export function useCampaignActions(onDone: () => void) {
  const t = useTranslations("campaigns");
  const toast = useToast();
  const errorText = useErrorText();
  const [busy, setBusy] = React.useState<string | null>(null);
  const act = async (c: Campaign, action: "start" | "pause") => {
    setBusy(c.id);
    try {
      await api(`/campaigns/${c.id}/${action}`, { method: "POST" });
      toast(action === "start" ? t("started") : t("paused"));
      onDone();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  };
  return { act, busy };
}

export function DaysLabel({ days }: { days: number[] }) {
  const t = useTranslations();
  const f = useFormat();
  if (days.length === 7) return <>{t("campaigns.everyDay")}</>;
  return <>{f.list([...days].sort().map((d) => t(`days.${d}`)))}</>;
}

