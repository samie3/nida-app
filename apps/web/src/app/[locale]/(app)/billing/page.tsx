"use client";
import { Check, CheckCircle2, CreditCard, FlaskConical, Loader2, Receipt, XCircle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { IntervalToggle, PlanGrid } from "@/components/billing/plan-grid";
import { useCan, useMe } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { INVOICE_ICONS, statusIcon } from "@/components/ui/status-icons";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";
import { formatSar, planName, type BillingSummary, type Interval, type Invoice, type Plan } from "@/lib/billing";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const STATUS_TONE = { trialing: "accent", active: "success", past_due: "warning", canceled: "neutral", expired: "danger", none: "neutral" } as const;
const INV_TONE = { open: "warning", paid: "success", failed: "danger", void: "neutral" } as const;

function BillingInner() {
  const t = useTranslations("billing");
  const tc = useTranslations("common");
  const locale = useLocale();
  const me = useMe();
  const isOwner = useCan("owner");
  const toast = useToast();
  const fmt = useFormat();
  const params = useSearchParams();
  const summary = useApi<BillingSummary>("/billing/summary");
  const plans = useApi<Plan[]>("/billing/plans");
  const invoices = useApi<Invoice[]>("/billing/invoices");
  const [interval, setInterval_] = React.useState<Interval>("month");
  const [busy, setBusy] = React.useState<string | null>(null);
  const [sandbox, setSandbox] = React.useState<Invoice | { id: string; total?: number } | null>(null);
  const [notice, setNotice] = React.useState<"pending" | "success" | "canceled" | "failed" | null>(null);

  const s = summary.data;
  const currency = locale === "ar" ? "ر.س" : "SAR";
  const money = (h: number) => `${formatSar(h, locale)} ${currency}`;
  const errorText = (e: unknown) => {
    const code = e instanceof ApiError ? e.detail : "generic";
    return t.has(`errors.${code}`) ? t(`errors.${code}`) : tc("errorGeneric");
  };
  const refreshAll = React.useCallback(() => {
    summary.reload();
    invoices.reload();
  }, [summary, invoices]);

  // Back from the hosted payment page: wait for the signed webhook to mark the invoice paid.
  React.useEffect(() => {
    const result = params.get("checkout");
    const invoice = params.get("invoice");
    if (!result || !invoice || params.get("fake")) return;
    if (result === "cancel") {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time notice from the URL
      setNotice("canceled");
      return;
    }
    setNotice("pending");
    let alive = true;
    let tries = 0;
    const poll = async () => {
      tries += 1;
      const inv = await api<Invoice>(`/billing/invoices/${invoice}`).catch(() => null);
      if (!alive) return;
      if (inv?.status === "paid") {
        // Full reload: banners and limits everywhere read the new plan.
        window.location.replace(`/${locale}/billing?paid=1`);
      } else if (inv?.status === "failed") setNotice("failed");
      else if (tries < 15) setTimeout(poll, 2000);
    };
    poll();
    return () => {
      alive = false;
    };
  }, [params, locale]);
  React.useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time notice from the URL
    if (params.get("paid")) setNotice("success");
  }, [params]);

  const checkout = async (p: Plan) => {
    setBusy(p.code);
    try {
      const r = await api<{ invoice_id: string; url: string }>("/billing/checkout", {
        method: "POST",
        body: { plan_code: p.code, interval, locale },
      });
      if (s?.sandbox) {
        const inv = await api<Invoice>(`/billing/invoices/${r.invoice_id}`).catch(() => null);
        setSandbox(inv ?? { id: r.invoice_id });
        setBusy(null);
        invoices.reload();
      } else {
        toast(t("redirecting"));
        window.location.assign(r.url);
      }
    } catch (e) {
      toast(errorText(e), "error");
      setBusy(null);
    }
  };

  const payOpen = (inv: Invoice) => {
    if (s?.sandbox) setSandbox(inv);
    else if (inv.checkout_url) window.location.assign(inv.checkout_url);
  };

  const simulate = async (outcome: "paid" | "failed") => {
    if (!sandbox) return;
    setBusy(`sim-${outcome}`);
    try {
      await api("/billing/fake-pay", { method: "POST", body: { invoice_id: sandbox.id, outcome } });
      setSandbox(null);
      if (outcome === "paid") window.location.replace(`/${locale}/billing?paid=1`);
      else {
        setNotice("failed");
        refreshAll();
      }
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  };

  const toggleRenewal = async (resume: boolean) => {
    setBusy("renewal");
    try {
      const out = await api<BillingSummary>(resume ? "/billing/resume" : "/billing/cancel", { method: "POST" });
      summary.setData({ ...(s as BillingSummary), ...out });
      toast(resume ? t("resumed") : t("canceled"));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  };

  const verified = s?.email_verified ?? me.account?.email_verified ?? true;
  const currentCode = s?.plan?.code;

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={s?.sandbox ? <Badge tone="warning"><FlaskConical className="size-3" />{t("sandboxBadge")}</Badge> : undefined}
      />

      {notice && (
        <div
          role="status"
          className={cn(
            "mb-5 flex items-center gap-3 rounded-2xl px-4 py-3 text-sm font-medium animate-slide-up",
            notice === "success" ? "bg-success-soft text-success" : notice === "pending" ? "bg-accent-soft text-accent" : "bg-danger-soft text-danger",
          )}
        >
          {notice === "pending" ? <Loader2 className="size-4 animate-spin" /> : notice === "success" ? <CheckCircle2 className="size-4" /> : <XCircle className="size-4" />}
          {notice === "success" ? t("success") : notice === "pending" ? t("pending") : notice === "canceled" ? t("canceledCheckout") : t("failed")}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[1fr_1.3fr]">
        {/* Current plan */}
        <Card className="animate-slide-up">
          <CardHeader>
            <CardDescription>{t("current")}</CardDescription>
            {s ? (
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="text-2xl">{s.plan ? planName(s.plan, locale) : t("status.none")}</CardTitle>
                <Badge tone={STATUS_TONE[s.status]} icon={statusIcon(s.status)}>{t(`status.${s.status}`)}</Badge>
              </div>
            ) : (
              <Skeleton className="h-8 w-40" />
            )}
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {summary.error ? (
              <ErrorRow onRetry={summary.reload} />
            ) : !s ? (
              <Skeleton className="h-5 w-56" />
            ) : (
              <>
                <p className="text-sm text-muted">
                  {s.status === "trialing" && s.trial_ends_at
                    ? `${t("trialLeft", { days: fmt.number(s.trial_days_left ?? 0) })} · ${t("trialEnds", { date: fmt.date(s.trial_ends_at) })}`
                    : s.current_period_end
                      ? s.cancel_at_period_end
                        ? t("endsOn", { date: fmt.date(s.current_period_end) })
                        : t("renews", { date: fmt.date(s.current_period_end) })
                      : null}
                </p>
                {s.status === "active" && isOwner && (
                  <div>
                    <Button variant={s.cancel_at_period_end ? "secondary" : "ghost"} size="sm" loading={busy === "renewal"} onClick={() => toggleRenewal(s.cancel_at_period_end)}>
                      {s.cancel_at_period_end ? t("resume") : t("cancel")}
                    </Button>
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>

        {/* Usage */}
        <Card className="animate-slide-up">
          <CardHeader>
            <CardTitle>{t("usage")}</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-5 sm:grid-cols-3">
            {(["minutes", "lines", "seats"] as const).map((m) =>
              s ? <Meter key={m} label={t(m)} used={s.usage[m]} limit={s.limits[m]} /> : <Skeleton key={m} className="h-14" />,
            )}
          </CardContent>
        </Card>
      </div>

      {/* Plans */}
      <section className="mt-10 flex flex-col gap-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h2 className="text-xl font-semibold tracking-tight">{t("plans")}</h2>
            <p className="text-sm text-muted">{t("exVat")}</p>
          </div>
          <IntervalToggle value={interval} onChange={setInterval_} />
        </div>
        {!isOwner && <p className="rounded-xl bg-surface-muted px-4 py-2.5 text-sm text-muted">{t("ownerOnly")}</p>}
        {isOwner && !verified && <p className="rounded-xl bg-accent-soft px-4 py-2.5 text-sm text-accent">{t("verifyFirst")}</p>}
        {plans.error ? (
          <ErrorRow onRetry={plans.reload} />
        ) : !plans.data ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-96 rounded-[1.75rem]" />
            ))}
          </div>
        ) : (
          <PlanGrid
            plans={plans.data}
            interval={interval}
            highlight={currentCode}
            action={(p) => {
              const isCurrent = p.code === currentCode && s?.status === "active" && s.interval === interval;
              if (p.price_monthly === null)
                return (
                  <Link href="/welcome#demo" className={cn(buttonVariants({ variant: "secondary" }), "w-full")}>
                    {t("contactSales")}
                  </Link>
                );
              if (isCurrent && s && !s.cancel_at_period_end)
                return (
                  <Button className="w-full" variant="secondary" disabled>
                    <Check /> {t("currentPlan")}
                  </Button>
                );
              return (
                <Button
                  className="w-full"
                  variant={p.code === currentCode || (!currentCode && p.is_featured) ? "primary" : "secondary"}
                  disabled={!isOwner || !verified || busy !== null}
                  loading={busy === p.code}
                  onClick={() => checkout(p)}
                >
                  {isCurrent ? t("renew") : t("choose", { plan: planName(p, locale) })}
                </Button>
              );
            }}
          />
        )}
      </section>

      {/* Invoices */}
      <section className="mt-10">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Receipt className="size-4 text-accent" aria-hidden />
              {t("invoices")}
            </CardTitle>
          </CardHeader>
          <CardContent className="px-0 sm:px-0">
            {invoices.error ? (
              <div className="px-6"><ErrorRow onRetry={invoices.reload} /></div>
            ) : !invoices.data ? (
              <div className="flex flex-col gap-2 px-6">
                {Array.from({ length: 3 }).map((_, i) => (
                  <Skeleton key={i} className="h-12" />
                ))}
              </div>
            ) : invoices.data.length === 0 ? (
              <EmptyState icon={Receipt} title={t("noInvoices")} description={t("noInvoicesBody")} />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-sm">
                  <thead>
                    <tr className="border-b border-border text-start text-xs text-subtle">
                      <th className="px-6 py-2 text-start font-medium">{t("number")}</th>
                      <th className="px-3 py-2 text-start font-medium">{t("date")}</th>
                      <th className="px-3 py-2 text-start font-medium">{t("period")}</th>
                      <th className="px-3 py-2 text-end font-medium">{t("amount")}</th>
                      <th className="px-6 py-2 text-end font-medium" />
                    </tr>
                  </thead>
                  <tbody>
                    {invoices.data.map((inv) => (
                      <tr key={inv.id} className="border-b border-border last:border-0">
                        <td className="px-6 py-3 font-medium" dir="ltr">{inv.number}</td>
                        <td className="px-3 py-3 text-muted">{fmt.date(inv.created_at)}</td>
                        <td className="px-3 py-3 text-muted">
                          {inv.period_start && inv.period_end ? `${fmt.date(inv.period_start)} – ${fmt.date(inv.period_end)}` : "—"}
                        </td>
                        <td className="px-3 py-3 text-end tabular">
                          <span className="font-medium">{money(inv.total)}</span>
                          <span className="block text-xs text-subtle">{t("vatIncl", { vat: money(inv.vat) })}</span>
                        </td>
                        <td className="px-6 py-3 text-end">
                          <div className="flex items-center justify-end gap-2">
                            <Badge tone={INV_TONE[inv.status]} icon={statusIcon(inv.status, INVOICE_ICONS)}>{t(`inv.${inv.status}`)}</Badge>
                            {inv.status === "open" && isOwner && (
                              <Button size="sm" onClick={() => payOpen(inv)}>
                                <CreditCard className="size-4" />
                                {t("pay")}
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      </section>

      <Sheet
        open={sandbox !== null}
        onClose={() => setSandbox(null)}
        title={t("sandboxTitle")}
        description={t("sandboxBody")}
        closeLabel={tc("close")}
        footer={
          <>
            <Button variant="danger-soft" loading={busy === "sim-failed"} disabled={busy !== null} onClick={() => simulate("failed")}>
              {t("sandboxFail")}
            </Button>
            <Button loading={busy === "sim-paid"} disabled={busy !== null} onClick={() => simulate("paid")}>
              {t("sandboxPay")}
            </Button>
          </>
        }
      >
        <div className="flex flex-col items-center gap-4 py-6 text-center">
          <div className="flex size-16 items-center justify-center rounded-3xl bg-warning-soft text-warning">
            <FlaskConical className="size-7" aria-hidden />
          </div>
          {sandbox && "total" in sandbox && typeof sandbox.total === "number" && (
            <p className="text-3xl font-semibold tabular">{money(sandbox.total)}</p>
          )}
          {sandbox && "description" in sandbox && (
            <p className="text-sm text-muted" dir="ltr">
              {sandbox.number} · {sandbox.description}
            </p>
          )}
        </div>
      </Sheet>
    </>
  );
}

function Meter({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const t = useTranslations("billing");
  const fmt = useFormat();
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="text-muted">{label}</span>
        <span className="font-medium tabular">
          {limit === null ? t("unlimited") : t("of", { used: fmt.number(used), limit: fmt.number(limit) })}
        </span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-surface-muted" role="progressbar" aria-label={label} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div
          className={cn("h-full rounded-full transition-all duration-700", pct >= 90 ? "bg-danger" : pct >= 70 ? "bg-warning" : "bg-accent")}
          style={{ width: `${limit === null ? 0 : Math.max(pct, used > 0 ? 3 : 0)}%` }}
        />
      </div>
    </div>
  );
}

function ErrorRow({ onRetry }: { onRetry: () => void }) {
  const tc = useTranslations("common");
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl bg-danger-soft px-4 py-3 text-sm text-danger">
      {tc("errorGeneric")}
      <Button size="sm" variant="secondary" onClick={onRetry}>
        {tc("retry")}
      </Button>
    </div>
  );
}

export default function BillingPage() {
  return (
    <React.Suspense>
      <BillingInner />
    </React.Suspense>
  );
}
