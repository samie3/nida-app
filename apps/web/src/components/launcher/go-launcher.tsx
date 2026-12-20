"use client";
import { Cloud, House, RefreshCw } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { StatusDot, type Health } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { browserProbe, landing, pickTarget, targets, type Target } from "@/lib/launcher";

const ICON = { home: House, online: Cloud } as const;

export function GoLauncher({ home, online, locale }: { home: string; online: string; locale: string }) {
  const t = useTranslations("go");
  const list = React.useMemo(() => targets(home, online), [home, online]);
  const [state, setState] = React.useState<Record<string, Health>>({});
  const [busy, setBusy] = React.useState(true);
  const [failed, setFailed] = React.useState(false);

  const run = React.useCallback(() => {
    setBusy(true);
    setFailed(false);
    setState({});
    pickTarget(list, browserProbe, (id, up) => setState((s) => ({ ...s, [id]: up ? "green" : "red" }))).then(
      (target) => {
        if (target) {
          window.location.replace(landing(target, locale));
          return;
        }
        setBusy(false);
        setFailed(true);
      },
    );
  }, [list, locale]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- first check on open
  React.useEffect(run, [run]);

  const waking = busy && state.home === "red" && !state.online;
  const label = (s: Health | undefined) => t(s === "green" ? "up" : s === "red" ? "down" : "checking");
  const open = (target: Target) => window.location.assign(landing(target, locale));

  return (
    <div className="mx-auto flex min-h-dvh max-w-md flex-col justify-center gap-6 px-4 py-10">
      <div className="flex flex-col gap-1 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{t("title")}</h1>
        <p className="text-sm text-muted" aria-live="polite">
          {failed ? t("noneUp") : waking ? t("waking") : t("opening")}
        </p>
      </div>
      <Card className="divide-y divide-[var(--border)] animate-slide-up">
        {list.map((target) => {
          const Icon = ICON[target.id];
          return (
            <button
              key={target.id}
              type="button"
              onClick={() => open(target)}
              title={t(target.id === "home" ? "openHome" : "openOnline")}
              aria-label={t(target.id === "home" ? "openHome" : "openOnline")}
              className="flex w-full items-center justify-between gap-3 px-5 py-4 text-start transition-colors hover:bg-surface-muted"
            >
              <span className="flex items-center gap-3 text-sm font-medium">
                <Icon className="size-4 text-muted" aria-hidden />
                {t(target.id)}
              </span>
              <StatusDot status={state[target.id] ?? "unknown"} label={label(state[target.id])} />
            </button>
          );
        })}
      </Card>
      {failed && (
        <Button variant="secondary" onClick={run} className="self-center">
          <RefreshCw /> {t("retry")}
        </Button>
      )}
    </div>
  );
}
