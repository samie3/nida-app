"use client";
import { Bell, BellOff } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { usePoll } from "@/components/calls/shared";
import { EmptyState } from "@/components/ui/empty-state";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Item = { id: string; title: string; body: string; link: string; read: boolean; created_at: string };
type Feed = { unread: number; items: Item[] };

/** The bell: notices from automations ("hot lead", tasks). "Read" is per person, not per company. */
export function NotificationBell({ className }: { className?: string }) {
  const t = useTranslations("notifications");
  const tc = useTranslations("common");
  const f = useFormat();
  const { data, loading, reload, setData } = useApi<Feed>("/notifications");
  usePoll(reload, 60000);
  const [open, setOpen] = React.useState(false);
  const unread = data?.unread ?? 0;

  const show = async () => {
    setOpen(true);
    if (unread > 0) {
      await api("/notifications/read", { method: "POST" }).catch(() => undefined);
      // keep the "new" dots for this opening; the count goes to zero
      if (data) setData({ ...data, unread: 0 });
    }
  };
  const close = () => {
    setOpen(false);
    reload();
  };

  return (
    <>
      <button
        onClick={show}
        aria-label={unread ? t("labelUnread", { n: unread }) : t("label")}
        title={t("label")}
        className={cn("relative rounded-lg p-2 text-muted transition hover:bg-surface-muted hover:text-fg", className)}
      >
        <Bell className="size-4" />
        {unread > 0 && (
          <span className="absolute -end-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] font-semibold text-white tabular">
            {unread > 9 ? "9+" : f.number(unread)}
          </span>
        )}
      </button>
      <Sheet open={open} onClose={close} title={t("title")} closeLabel={tc("close")}>
        {loading && !data ? (
          <SkeletonRows rows={4} />
        ) : !data?.items.length ? (
          <EmptyState icon={BellOff} title={t("emptyTitle")} description={t("emptyBody")} />
        ) : (
          <ul className="flex flex-col gap-2">
            {data.items.map((n) => {
              const body = (
                <>
                  <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", n.read ? "bg-transparent" : "bg-accent")} />
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium" dir="auto">
                      {n.title}
                    </span>
                    {n.body && (
                      <span className="block whitespace-pre-line text-xs text-muted" dir="auto">
                        {n.body}
                      </span>
                    )}
                    <span className="mt-0.5 block text-[11px] text-subtle">{f.ago(n.created_at)}</span>
                  </span>
                </>
              );
              return (
                <li key={n.id}>
                  {n.link ? (
                    <Link href={n.link} onClick={close} className="flex gap-3 rounded-2xl p-3 transition hover:bg-surface-muted">
                      {body}
                    </Link>
                  ) : (
                    <div className="flex gap-3 rounded-2xl p-3">{body}</div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Sheet>
    </>
  );
}
