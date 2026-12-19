"use client";
import { useTranslations } from "next-intl";
import * as React from "react";
import { AppShell } from "@/components/shell/app-shell";
import { InstallPrompt } from "@/components/pwa/pwa";
import { MeContext } from "@/components/shell/me-context";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useRouter } from "@/i18n/navigation";
import { api, ApiError, type Me } from "@/lib/api";

/** Loads the signed-in user once and renders the dashboard shell around every page. */
export default function AppLayout({ children }: { children: React.ReactNode }) {
  const t = useTranslations("common");
  const [me, setMe] = React.useState<Me | null>(null);
  const [failed, setFailed] = React.useState(false);
  const router = useRouter();

  const load = React.useCallback(() => {
    setFailed(false);
    api<Me>("/auth/me")
      .then(setMe)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) {
          router.replace("/login");
        } else setFailed(true);
      });
  }, [router]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data load
  React.useEffect(load, [load]);

  if (failed)
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-4 p-6 text-center">
        <p className="text-lg font-semibold">{t("offlineTitle")}</p>
        <p className="max-w-sm text-sm text-muted">{t("offlineBody")}</p>
        <Button onClick={load}>{t("retry")}</Button>
      </div>
    );

  if (!me)
    return (
      <div className="flex min-h-dvh">
        <div className="hidden w-[264px] flex-col gap-3 p-4 lg:flex">
          <Skeleton className="h-8 w-32" />
          {Array.from({ length: 9 }).map((_, i) => (
            <Skeleton key={i} className="h-8 w-full" />
          ))}
        </div>
        <div className="flex flex-1 flex-col gap-4 p-6 lg:p-10">
          <Skeleton className="h-9 w-56" />
          <Skeleton className="h-4 w-80" />
          <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-28" />
            ))}
          </div>
        </div>
      </div>
    );

  return (
    <MeContext.Provider value={me}>
      <AppShell me={me}>{children}</AppShell>
      <InstallPrompt />
    </MeContext.Provider>
  );
}
