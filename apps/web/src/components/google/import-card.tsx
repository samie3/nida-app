"use client";
import { CheckCircle2, Sheet as SheetIcon, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Link } from "@/i18n/navigation";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { GoogleMark } from "./google-tab";
import type { GoogleStatus } from "./types";

/** "From Google" card on the Import page: Google Contacts and Google Sheets live on the Google Workspace tab. */
export function GoogleImportCard() {
  const t = useTranslations("google.importCard");
  const { data } = useApi<GoogleStatus>("/google/status");
  const connected = data?.status === "connected";
  const has = (f: "contacts" | "sheets") => connected && !!data?.features.includes(f);

  return (
    <Card className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center">
      <div className="flex min-w-0 flex-1 items-center gap-4">
        <div className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-surface-solid shadow-sm ring-1 ring-[var(--border)]">
          <GoogleMark className="size-7" />
        </div>
        <div className="min-w-0">
          <p className="font-semibold">{t("title")}</p>
          <p className="text-sm text-muted">{data && !connected ? t("notConnected") : t("body")}</p>
        </div>
      </div>
      {!data ? (
        <Skeleton className="h-9 w-48 rounded-xl" />
      ) : connected ? (
        <div className="flex flex-wrap gap-2">
          {(["contacts", "sheets"] as const).map((f) => {
            const Icon = f === "contacts" ? Users : SheetIcon;
            return (
              <Link
                key={f}
                href="/integrations?tab=google"
                className={cn(buttonVariants({ size: "sm", variant: has(f) ? "secondary" : "ghost" }), !has(f) && "opacity-60")}
              >
                <Icon /> {t(f)}
                {has(f) && <CheckCircle2 className="text-success" />}
              </Link>
            );
          })}
        </div>
      ) : (
        <Link href="/integrations?tab=google" className={buttonVariants({ size: "sm" })}>
          {t("connect")}
        </Link>
      )}
    </Card>
  );
}
