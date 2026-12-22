"use client";
import { Bot, History, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { usePoll } from "@/components/calls/shared";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useFormat } from "@/lib/format";
import { reasonKey, type ActionLogRow } from "@/lib/social";
import { useApi } from "@/lib/use-api";
import { PlatformMark } from "./platform-icon";

export function ActivityLog() {
  const t = useTranslations("social.log");
  const tk = useTranslations("social.kind");
  const ts = useTranslations("social.status");
  const tr = useTranslations("social.reason");
  const f = useFormat();
  const { data, reload } = useApi<ActionLogRow[]>("/social/log?limit=100");
  usePoll(reload, 15000);
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>
      <CardContent>
        {!data ? (
          <SkeletonRows rows={4} />
        ) : data.length === 0 ? (
          <EmptyState icon={History} title={t("empty")} description={t("emptyBody")} />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.map((r) => (
              <li key={r.id} className="flex items-start gap-3 py-3">
                <PlatformMark platform={r.platform} className="mt-0.5" />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-medium">{tk(r.kind)}</span>
                    <Badge tone={r.status === "sent" ? "success" : r.status === "failed" ? "danger" : "warning"}>
                      {r.status === "sent" ? ts("sent") : `${ts(r.status)} · ${tr(reasonKey(r.reason))}`}
                    </Badge>
                    <span
                      className="inline-flex items-center text-subtle"
                      role="img"
                      aria-label={r.auto ? t("auto") : t("manual")}
                      data-tip={r.auto ? t("auto") : t("manual")}
                    >
                      {r.auto ? <Bot className="size-3.5" /> : <UserRound className="size-3.5" />}
                    </span>
                    <span className="ms-auto text-[11px] text-subtle">{f.ago(r.created_at)}</span>
                  </div>
                  {r.incoming && (
                    <p className="mt-1 truncate text-xs text-muted">
                      {r.author && (
                        <>
                          <bdi dir="ltr">@{r.author.replace(/^@/, "")}</bdi>
                          {" · "}
                        </>
                      )}
                      <bdi>{r.incoming}</bdi>
                    </p>
                  )}
                  {r.text && (
                    <p className="mt-1 line-clamp-2 text-xs">
                      ↳ <bdi>{r.text}</bdi>
                    </p>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
