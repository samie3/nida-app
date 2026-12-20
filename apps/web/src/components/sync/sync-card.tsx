"use client";
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  Cloud,
  CloudOff,
  ExternalLink,
  House,
  RefreshCw,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Badge, StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { syncFix, type SyncStatus } from "@/lib/sync";

/** PC ⇄ online copy: last sync, what moved each way, problems (each one opens its fix), Sync now. */
export function SyncCard() {
  const t = useTranslations("syncCard");
  const fmt = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const { data, error, reload } = useApi<SyncStatus>("/platform/sync");
  const [running, setRunning] = React.useState(false);
  const [help, setHelp] = React.useState<string | null>(null);
  const startedAt = React.useRef<string | null>(null);

  // While a "Sync now" runs in the background, poll until the last-sync time (or the error) changes.
  React.useEffect(() => {
    if (!running) return;
    const id = window.setInterval(reload, 2000);
    const stop = window.setTimeout(() => setRunning(false), 120_000);
    return () => {
      window.clearInterval(id);
      window.clearTimeout(stop);
    };
  }, [running, reload]);
  React.useEffect(() => {
    if (!running || !data) return;
    const mark = `${data.last_ok_at}|${data.last_error}|${data.problems.find((p) => p.at)?.at ?? ""}`;
    if (startedAt.current !== null && mark !== startedAt.current) setRunning(false);
  }, [data, running]);

  const syncNow = async () => {
    if (!data) return;
    startedAt.current = `${data.last_ok_at}|${data.last_error}|${data.problems.find((p) => p.at)?.at ?? ""}`;
    try {
      await api("/platform/sync/run", { method: "POST" });
      setRunning(true);
    } catch (e) {
      toast(errorText(e), "error");
    }
  };

  if (error)
    return (
      <Card className="flex items-center justify-between gap-3 p-4 text-sm">
        <span className="text-muted">{t("loadError")}</span>
        <Button size="sm" variant="secondary" onClick={reload}>
          <RefreshCw /> {t("retry")}
        </Button>
      </Card>
    );
  if (!data)
    return (
      <Card className="p-5">
        <Skeleton className="h-5 w-40" />
        <Skeleton className="mt-3 h-4 w-64" />
      </Card>
    );

  const standby = data.role === "standby";
  const ok = data.problems.length === 0;
  const last = standby ? data.peer_last_seen_at : data.last_ok_at;
  const counts: { key: string; icon: LucideIcon; n: number; errs: number }[] = [
    { key: "pulled", icon: ArrowDownToLine, n: data.pulled.applied + data.pulled.deleted, errs: data.pulled.errors + data.pulled.conflicts + data.pulled.missing_parent },
    { key: "pushed", icon: ArrowUpFromLine, n: data.pushed.applied + data.pushed.deleted, errs: data.pushed.errors + data.pushed.conflicts + data.pushed.missing_parent },
  ];

  return (
    <Card id="sync" className="flex flex-col gap-4 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent">
            {standby ? <Cloud className="size-4" aria-hidden /> : <House className="size-4" aria-hidden />}
          </span>
          <div className="min-w-0">
            <p className="font-semibold">{t("title")}</p>
            <p className="text-sm text-muted">{standby ? t("roleStandby") : t("rolePrimary")}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <StatusDot status={running ? "yellow" : ok ? "green" : data.last_error ? "red" : "yellow"} label={running ? t("running") : ok ? t("healthy") : t("attention")} />
          {data.can_run && (
            <Button size="sm" variant="secondary" onClick={syncNow} loading={running}>
              <RefreshCw /> {t("syncNow")}
            </Button>
          )}
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <div className="flex flex-col gap-1 rounded-xl bg-surface-muted px-3 py-2.5">
          <dt className="text-xs text-muted">{standby ? t("pcLastSeen") : t("lastSync")}</dt>
          <dd className="font-medium" title={last ? fmt.dateTime(last) : undefined}>
            {last ? fmt.ago(last) : t("never")}
          </dd>
        </div>
        {!standby &&
          counts.map(({ key, icon: Icon, n, errs }) => (
            <div key={key} className="flex flex-col gap-1 rounded-xl bg-surface-muted px-3 py-2.5" title={t(`${key}Hint`)}>
              <dt className="flex items-center gap-1.5 text-xs text-muted">
                <Icon className="size-3.5" aria-hidden /> {t(key)}
              </dt>
              <dd className="flex items-center gap-2 font-medium">
                {fmt.number(n)}
                {errs > 0 && (
                  <Badge tone="warning" title={t("rowErrors", { n: errs })} aria-label={t("rowErrors", { n: errs })}>
                    <TriangleAlert className="size-3" aria-hidden /> {fmt.number(errs)}
                  </Badge>
                )}
              </dd>
            </div>
          ))}
        {!standby && data.online_url && (
          <div className="flex flex-col gap-1 rounded-xl bg-surface-muted px-3 py-2.5">
            <dt className="text-xs text-muted">{t("onlineCopy")}</dt>
            <dd>
              <a href={data.online_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 font-medium hover:text-accent" title={data.online_url}>
                {data.online_up === false ? <CloudOff className="size-3.5 text-warning" aria-hidden /> : <Cloud className="size-3.5 text-success" aria-hidden />}
                {data.online_up === false ? t("asleep") : t("awake")}
              </a>
            </dd>
          </div>
        )}
      </dl>

      {data.problems.length > 0 && (
        <ul className="flex flex-col gap-2">
          {data.problems.map((p) => {
            const fix = syncFix(p.code, data);
            const body = (
              <>
                <TriangleAlert className="size-4 shrink-0 text-warning" aria-hidden />
                <span className="min-w-0 flex-1">
                  {t.has(`problems.${p.code}`) ? t(`problems.${p.code}`, { n: p.count ?? 0 }) : t("problems.unknown")}
                  {p.at && <span className="ms-1 text-xs text-subtle">· {fmt.ago(p.at)}</span>}
                </span>
                <span className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-accent">
                  {t(`fix.${fix.label}`)}
                  {fix.kind === "external" ? <ExternalLink className="size-3.5" aria-hidden /> : null}
                </span>
              </>
            );
            const cls = "flex w-full items-center gap-3 rounded-xl bg-warning-soft px-3 py-2.5 text-start text-sm transition hover:opacity-90";
            return (
              <li key={p.code}>
                {fix.kind === "sync" && data.can_run ? (
                  <button type="button" className={cls} onClick={syncNow} disabled={running}>
                    {body}
                  </button>
                ) : fix.kind === "external" ? (
                  <a className={cls} href={fix.href} target="_blank" rel="noreferrer">
                    {body}
                  </a>
                ) : (
                  <>
                    <button type="button" className={cls} aria-expanded={help === p.code} onClick={() => setHelp(help === p.code ? null : p.code)}>
                      {body}
                    </button>
                    {help === p.code && <p className="px-3 pt-2 text-sm text-muted">{t.has(`how.${p.code}`) ? t(`how.${p.code}`) : t("how.unknown")}</p>}
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
