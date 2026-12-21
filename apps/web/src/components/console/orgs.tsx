"use client";
import { BadgeCheck, Ban, Building2, MailQuestionMark, Search } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useMe } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { INVOICE_ICONS, statusIcon } from "@/components/ui/status-icons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { formatSar, planName } from "@/lib/billing";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { LoadError, RowsSkeleton, STATUS_TONE } from "./shared";
import type { AdminPlan, OrgDetail, OrgRow } from "./types";

export function OrgsTab() {
  const t = useTranslations("owner");
  const tb = useTranslations("billing");
  const fmt = useFormat();
  const [q, setQ] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [open, setOpen] = React.useState<string | null>(null);
  React.useEffect(() => {
    const id = setTimeout(() => setQuery(q.trim()), 250);
    return () => clearTimeout(id);
  }, [q]);
  const { data, error, reload } = useApi<OrgRow[]>(`/platform/orgs${query ? `?q=${encodeURIComponent(query)}` : ""}`);

  return (
    <div className="flex flex-col gap-4">
      <div className="relative max-w-sm">
        <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-subtle" aria-hidden />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
      </div>
      {error ? (
        <LoadError onRetry={reload} />
      ) : !data ? (
        <RowsSkeleton />
      ) : data.length === 0 ? (
        <Card>
          <EmptyState icon={Building2} title={t("noOrgs")} description={t("noOrgsBody")} />
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-subtle">
                  {(["company", "plan", "status", "users", "minutes", "created"] as const).map((c) => (
                    <th key={c} className="px-4 py-3 text-start font-medium first:ps-6">
                      {t(`col.${c}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.map((o) => (
                  <tr
                    key={o.id}
                    onClick={() => setOpen(o.id)}
                    className="cursor-pointer border-b border-border transition-colors last:border-0 hover:bg-surface-muted"
                  >
                    <td className="px-4 py-3 ps-6">
                      <button className="text-start" onClick={() => setOpen(o.id)}>
                        <span className="flex items-center gap-2 font-medium">
                          {o.name}
                          {!o.is_active && <Badge tone="danger" icon={Ban}>{t("suspended")}</Badge>}
                          {o.signup_source === "self_serve" && <Badge>{t("selfServe")}</Badge>}
                        </span>
                        <span className="block text-xs text-subtle" dir="ltr">{o.owner_email ?? "—"}</span>
                      </button>
                    </td>
                    <td className="px-4 py-3 text-muted">{o.plan_code ?? "—"}</td>
                    <td className="px-4 py-3">
                      <Badge tone={STATUS_TONE[o.status]} icon={statusIcon(o.status)}>{tb(`status.${o.status}`)}</Badge>
                    </td>
                    <td className="px-4 py-3 tabular">{fmt.number(o.users)}</td>
                    <td className="px-4 py-3 tabular">{fmt.number(o.minutes_used)}</td>
                    <td className="px-4 py-3 text-muted">{o.created_at ? fmt.date(o.created_at) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      <OrgSheet id={open} onClose={() => setOpen(null)} onChanged={reload} />
    </div>
  );
}

function OrgSheet({ id, onClose, onChanged }: { id: string | null; onClose: () => void; onChanged: () => void }) {
  const t = useTranslations("owner");
  const tr = useTranslations("roles");
  const tb = useTranslations("billing");
  const tc = useTranslations("common");
  const tp = useTranslations("site.pricing");
  const te = useTranslations("errors");
  const locale = useLocale();
  const me = useMe();
  const fmt = useFormat();
  const toast = useToast();
  const detail = useApi<OrgDetail>(id ? `/platform/orgs/${id}` : null);
  const plans = useApi<AdminPlan[]>(id ? "/platform/plans" : null);
  const [busy, setBusy] = React.useState<string | null>(null);
  const d = detail.data && detail.data.org.id === id ? detail.data : null;

  const act = async (key: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(key);
    try {
      await fn();
      toast(ok);
      detail.reload();
      onChanged();
    } catch (e) {
      const code = e instanceof ApiError ? e.detail : "generic";
      toast(te.has(code) ? te(code) : te("generic"), "error");
    } finally {
      setBusy(null);
    }
  };

  const changePlan = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const num = (k: string) => {
      const v = String(f.get(k) ?? "").trim();
      return v === "" ? undefined : Number(v);
    };
    const overrides: Record<string, number> = {};
    for (const m of ["minutes", "lines", "seats"]) {
      const v = num(`ov_${m}`);
      if (v !== undefined && !Number.isNaN(v)) overrides[m] = v;
    }
    const body: Record<string, unknown> = { plan_code: f.get("plan_code"), interval: f.get("interval"), limit_overrides: overrides };
    const active = num("period_days");
    const trial = num("trial_days");
    if (active) body.period_days = active;
    else if (trial !== undefined) body.trial_days = trial;
    act("plan", () => api(`/platform/orgs/${id}/subscription`, { method: "PUT", body }), t("applied"));
  };

  const suspend = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const reason = String(new FormData(e.currentTarget).get("reason") ?? "");
    act("suspend", () => api(`/platform/orgs/${id}/suspend`, { method: "POST", body: { reason } }), t("suspendedOk"));
  };

  return (
    <Sheet open={id !== null} onClose={onClose} title={d?.org.name ?? t("detail")} description={d?.org.owner_email ?? undefined} closeLabel={tc("close")}>
      {detail.error ? (
        <LoadError onRetry={detail.reload} />
      ) : !d ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-20" />
          <Skeleton className="h-40" />
          <Skeleton className="h-32" />
        </div>
      ) : (
        <div className="flex flex-col gap-6">
          <section className="grid grid-cols-3 gap-2 text-center">
            {(["minutes", "lines", "seats"] as const).map((m) => (
              <div key={m} className="rounded-2xl bg-surface-muted p-3">
                <p className="text-xs text-muted">{tb(m)}</p>
                <p className="font-semibold tabular">
                  {fmt.number(d.billing.usage[m])}
                  <span className="text-subtle"> / {d.billing.limits[m] === null ? "∞" : fmt.number(d.billing.limits[m] as number)}</span>
                </p>
              </div>
            ))}
          </section>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={STATUS_TONE[d.billing.status]} icon={statusIcon(d.billing.status)}>{tb(`status.${d.billing.status}`)}</Badge>
            {d.billing.plan && <span className="font-medium">{planName(d.billing.plan, locale)}</span>}
            {d.billing.current_period_end && <span className="text-muted">· {tb("renews", { date: fmt.date(d.billing.current_period_end) })}</span>}
            {d.billing.status === "trialing" && d.billing.trial_ends_at && (
              <span className="text-muted">· {tb("trialEnds", { date: fmt.date(d.billing.trial_ends_at) })}</span>
            )}
          </div>

          {/* Change plan */}
          <form onSubmit={changePlan} className="flex flex-col gap-3 rounded-2xl border border-border p-4">
            <p className="font-semibold">{t("changePlan")}</p>
            <div className="grid grid-cols-2 gap-3">
              <Field label={t("plan")} htmlFor="cp-plan">
                <Select id="cp-plan" name="plan_code" defaultValue={d.billing.plan?.code ?? "starter"} key={d.billing.plan?.code}>
                  {(plans.data ?? []).map((p) => (
                    <option key={p.code} value={p.code}>
                      {planName(p, locale)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label={tb("period")} htmlFor="cp-int">
                <Select id="cp-int" name="interval" defaultValue={d.billing.interval ?? "month"}>
                  <option value="month">{tp("monthly")}</option>
                  <option value="year">{tp("yearly")}</option>
                </Select>
              </Field>
              <Field label={t("activeDays")} htmlFor="cp-days">
                <Input id="cp-days" name="period_days" type="number" min={1} max={3660} inputMode="numeric" dir="ltr" />
              </Field>
              <Field label={t("trialDays")} htmlFor="cp-trial">
                <Input id="cp-trial" name="trial_days" type="number" min={0} max={365} inputMode="numeric" dir="ltr" />
              </Field>
            </div>
            <p className="text-xs text-muted">{t("overrides")}</p>
            <div className="grid grid-cols-3 gap-2">
              {(["minutes", "lines", "seats"] as const).map((m) => (
                <Field key={m} label={tb(m)} htmlFor={`ov-${m}`}>
                  <Input
                    id={`ov-${m}`}
                    name={`ov_${m}`}
                    type="number"
                    min={0}
                    inputMode="numeric"
                    dir="ltr"
                    defaultValue={d.billing.limit_overrides?.[m] ?? ""}
                  />
                </Field>
              ))}
            </div>
            <Button type="submit" loading={busy === "plan"} className="self-end">
              {t("apply")}
            </Button>
          </form>

          {/* Suspend */}
          {d.org.id !== me.org.id &&
            (d.org.is_active ? (
              <form onSubmit={suspend} className="flex flex-col gap-3 rounded-2xl border border-danger/30 p-4">
                <Field label={t("reason")} htmlFor="sus-reason">
                  <Input id="sus-reason" name="reason" maxLength={500} />
                </Field>
                <Button type="submit" variant="danger-soft" loading={busy === "suspend"} className="self-end">
                  {t("suspend")}
                </Button>
              </form>
            ) : (
              <div className="flex items-center justify-between gap-3 rounded-2xl bg-danger-soft p-4 text-sm text-danger">
                <span>
                  {t("suspended")}
                  {d.org.suspended_reason ? ` · ${d.org.suspended_reason}` : ""}
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  loading={busy === "unsuspend"}
                  onClick={() => act("unsuspend", () => api(`/platform/orgs/${id}/unsuspend`, { method: "POST" }), t("unsuspendedOk"))}
                >
                  {t("unsuspend")}
                </Button>
              </div>
            ))}

          <section className="flex flex-col gap-2">
            <p className="font-semibold">{t("users")}</p>
            <ul className="flex flex-col divide-y divide-border rounded-2xl border border-border">
              {d.users.map((u) => (
                <li key={u.id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{u.full_name || u.email}</span>
                    <span className="block truncate text-xs text-subtle" dir="ltr">{u.email}</span>
                  </span>
                  <span className="flex shrink-0 items-center gap-1.5">
                    <Badge>{tr.has(u.role) ? tr(u.role) : u.role}</Badge>
                    <Badge tone={u.email_verified ? "success" : "warning"} icon={u.email_verified ? BadgeCheck : MailQuestionMark} compact>
                      {u.email_verified ? t("verified") : t("unverified")}
                    </Badge>
                  </span>
                </li>
              ))}
            </ul>
          </section>

          {d.invoices.length > 0 && (
            <section className="flex flex-col gap-2">
              <p className="font-semibold">{t("invoices")}</p>
              <ul className="flex flex-col divide-y divide-border rounded-2xl border border-border text-sm">
                {d.invoices.map((i) => (
                  <li key={i.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <span dir="ltr" className="font-medium">{i.number}</span>
                    <span className="tabular">{formatSar(i.total, locale)}</span>
                    <Badge tone={i.status === "paid" ? "success" : i.status === "open" ? "warning" : i.status === "failed" ? "danger" : "neutral"} icon={statusIcon(i.status, INVOICE_ICONS)}>
                      {tb(`inv.${i.status}`)}
                    </Badge>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="flex flex-col gap-2">
            <p className="font-semibold">{t("activity")}</p>
            <ol className="flex flex-col gap-2 text-sm">
              {d.audit.map((a, i) => (
                <li key={i} className="flex items-center justify-between gap-3">
                  <code className="rounded-md bg-surface-muted px-1.5 py-0.5 text-xs" dir="ltr">{a.action}</code>
                  <span className="text-xs text-subtle">{fmt.ago(a.created_at)}</span>
                </li>
              ))}
            </ol>
          </section>
        </div>
      )}
    </Sheet>
  );
}
