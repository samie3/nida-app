"use client";
import { useTranslations } from "next-intl";
import * as React from "react";
import { IntervalToggle, PlanGrid } from "@/components/billing/plan-grid";
import { Button, buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Link } from "@/i18n/navigation";
import type { Interval, Plan } from "@/lib/billing";
import { cn } from "@/lib/utils";

/**
 * Public pricing. Prices come from the API (edited in the owner console), never from code.
 * `initial` is fetched on the server when possible; otherwise the browser loads them.
 */
export function PublicPricing({ initial }: { initial: Plan[] | null }) {
  const t = useTranslations("site.pricing");
  const [plans, setPlans] = React.useState<Plan[] | null>(initial);
  const [failed, setFailed] = React.useState(false);
  const [interval, setPeriod] = React.useState<Interval>("month");

  const load = React.useCallback(() => {
    setFailed(false);
    fetch("/api/public/plans", { headers: { Accept: "application/json" } })
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then(setPlans)
      .catch(() => setFailed(true));
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- load prices once when the server couldn't
  React.useEffect(() => (initial ? undefined : load()), [initial, load]);

  return (
    <div className="flex flex-col items-center gap-10">
      <IntervalToggle value={interval} onChange={setPeriod} />
      <div className="w-full">
        {plans ? (
          <PlanGrid
            plans={plans}
            interval={interval}
            action={(p) =>
              p.price_monthly === null ? (
                <Link href="/welcome#demo" className={cn(buttonVariants({ variant: "secondary" }), "w-full")}>
                  {t("contact")}
                </Link>
              ) : (
                <Link
                  href={{ pathname: "/signup", query: { plan: p.code } }}
                  className={cn(buttonVariants({ variant: p.is_featured ? "primary" : "secondary" }), "w-full")}
                >
                  {t("choose")}
                </Link>
              )
            }
          />
        ) : failed ? (
          <div className="flex flex-col items-center gap-3 py-10 text-center text-muted">
            <p>{t("error")}</p>
            <Button variant="secondary" onClick={load}>
              {t("retry")}
            </Button>
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label={t("loading")} aria-busy>
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-[420px] rounded-[1.75rem]" />
            ))}
          </div>
        )}
      </div>
      <p className="text-center text-xs text-subtle">{t("exVat")}</p>
    </div>
  );
}
