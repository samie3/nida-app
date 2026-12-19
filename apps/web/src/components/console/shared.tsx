"use client";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export const STATUS_TONE = {
  trialing: "accent",
  active: "success",
  past_due: "warning",
  canceled: "neutral",
  expired: "danger",
  none: "neutral",
} as const;

export function LoadError({ onRetry }: { onRetry: () => void }) {
  const t = useTranslations("owner");
  const tc = useTranslations("common");
  return (
    <Card className="flex flex-col items-center gap-3 p-10 text-center">
      <p className="font-semibold">{t("loadError")}</p>
      <Button variant="secondary" onClick={onRetry}>
        {tc("retry")}
      </Button>
    </Card>
  );
}

export function RowsSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-2" aria-busy>
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-14 rounded-2xl" />
      ))}
    </div>
  );
}
