"use client";
import { CalendarClock, PhoneCall } from "lucide-react";
import { useTranslations } from "next-intl";
import { CallStatusBadge, DirectionIcon, OutcomeBadge, useDuration } from "@/components/calls/shared";
import type { CallPage, Callback } from "@/components/calls/types";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Link } from "@/i18n/navigation";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

/** Contact page: upcoming callbacks + recent calls (each opens the call with its recording). */
export function ContactCalls({ contactId }: { contactId: string }) {
  const t = useTranslations("contactCalls");
  const f = useFormat();
  const dur = useDuration();
  const calls = useApi<CallPage>(`/calls?contact_id=${contactId}&page_size=5`);
  const callbacks = useApi<Callback[]>(`/callbacks?status=pending&contact_id=${contactId}`);
  const loading = (calls.loading && !calls.data) || (callbacks.loading && !callbacks.data);
  const empty = !calls.data?.items.length && !callbacks.data?.length;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <PhoneCall className="size-4 text-accent" /> {t("title")}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {loading ? (
          <Skeleton className="h-20" />
        ) : empty ? (
          <p className="text-sm text-muted">{t("none")}</p>
        ) : (
          <>
            {!!callbacks.data?.length && (
              <div className="flex flex-col gap-2">
                <p className="text-xs font-medium text-muted">{t("callbacks")}</p>
                {callbacks.data.map((cb) => (
                  <div key={cb.id} className="flex items-center gap-2.5 rounded-xl bg-accent-soft/60 px-3 py-2 text-sm">
                    <CalendarClock className="size-4 shrink-0 text-accent" />
                    <span className="flex-1">{f.dateTime(cb.due_at)}</span>
                    {cb.requested_text && <span className="truncate text-xs text-muted">«{cb.requested_text}»</span>}
                  </div>
                ))}
              </div>
            )}
            {!!calls.data?.items.length && (
              <div className="flex flex-col gap-1">
                <p className="text-xs font-medium text-muted">{t("recentCalls")}</p>
                <ul className="flex flex-col">
                  {calls.data.items.map((c) => (
                    <li key={c.id}>
                      <Link href={`/calls/${c.id}`} className="-mx-2 flex items-center gap-2.5 rounded-xl px-2 py-2 transition hover:bg-surface-muted">
                        <DirectionIcon direction={c.direction} />
                        <span className="flex-1 text-sm">{f.ago(c.created_at)}</span>
                        {c.duration_seconds > 0 && <span className="text-xs tabular text-subtle">{dur(c.duration_seconds)}</span>}
                        {c.outcome ? <OutcomeBadge outcome={c.outcome} /> : <CallStatusBadge status={c.status} />}
                      </Link>
                    </li>
                  ))}
                </ul>
                {calls.data.total > calls.data.items.length && (
                  <Link href="/calls?tab=history" className="text-xs font-medium text-accent hover:underline">
                    {t("viewAll")}
                  </Link>
                )}
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
