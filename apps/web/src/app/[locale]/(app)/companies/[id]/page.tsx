"use client";
import { ArrowLeft, ArrowRight, Building2, Globe, HandCoins, Pencil, Phone as PhoneIcon, Plus, Trash2, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import * as React from "react";
import { CompanySheet } from "@/components/crm/company-sheet";
import { DealSheet } from "@/components/crm/deal-sheet";
import type { CompanyDetail, Deal } from "@/components/crm/types";
import type { Stage } from "@/components/leads/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

const STATUS_TONE = { open: "accent", won: "success", lost: "danger" } as const;

export default function CompanyPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations("crm.companies");
  const td = useTranslations("crm.deals");
  const tc = useTranslations("common");
  const f = useFormat();
  const locale = useLocale();
  const router = useRouter();
  const toast = useToast();
  const errorText = useErrorText();
  const canEdit = useCan("agent");
  const { data, error, reload } = useApi<CompanyDetail>(`/crm/companies/${id}`);
  const stages = useApi<Stage[]>("/pipeline/stages").data ?? [];
  const [editing, setEditing] = React.useState(false);
  const [deal, setDeal] = React.useState<Deal | null>(null);
  const [dealOpen, setDealOpen] = React.useState(false);
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  if (error)
    return (
      <Card>
        <EmptyState icon={Building2} title={error === "not_found" ? t("notFound") : t("errorTitle")} description={errorText(error)} action={<Link href="/companies">{t("backToList")}</Link>} />
      </Card>
    );
  if (!data)
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-10 w-64" />
        <div className="grid gap-4 lg:grid-cols-3">
          <Skeleton className="h-64 rounded-3xl lg:col-span-2" />
          <Skeleton className="h-64 rounded-3xl" />
        </div>
      </div>
    );

  return (
    <div className="flex flex-col gap-5">
      <Link href="/companies" className="flex w-fit items-center gap-1.5 text-sm text-muted hover:text-fg">
        <Back className="size-4" /> {t("title")}
      </Link>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between animate-slide-up">
        <div className="flex items-center gap-4">
          <div className="flex size-14 items-center justify-center rounded-2xl bg-accent-soft text-xl font-semibold text-accent">{data.name.slice(0, 1)}</div>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">{data.name}</h1>
            <p className="text-sm text-muted">{data.industry || t("noIndustry")}</p>
          </div>
        </div>
        {canEdit && (
          <div className="flex gap-2">
            <Button variant="secondary" size="icon" onClick={() => setEditing(true)} aria-label={tc("edit")} title={tc("edit")}>
              <Pencil />
            </Button>
            <ConfirmButton
              size="icon"
              aria-label={tc("delete")}
              title={tc("delete")}
              onConfirm={async () => {
                try {
                  await api(`/companies/${data.id}`, { method: "DELETE" });
                  toast(tc("deleted"));
                  router.replace("/companies");
                } catch (e) {
                  toast(errorText(e), "error");
                }
              }}
            >
              <Trash2 />
            </ConfirmButton>
          </div>
        )}
      </div>

      <div className="grid grid-cols-3 gap-3">
        {[
          { icon: Users, label: t("people"), value: f.number(data.contacts) },
          { icon: HandCoins, label: t("openDeals"), value: f.number(data.open_deals) },
          { icon: HandCoins, label: t("pipelineValue"), value: f.sar(data.open_value) },
        ].map((k) => (
          <Card key={k.label} className="flex flex-col gap-1 p-4">
            <span className="flex items-center gap-1.5 text-xs text-muted">
              <k.icon className="size-4 text-accent" /> {k.label}
            </span>
            <span className="truncate text-lg font-semibold tabular">{k.value}</span>
          </Card>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="flex flex-col gap-4 lg:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle>{t("peopleTitle")}</CardTitle>
            </CardHeader>
            <CardContent>
              {!data.people.length ? (
                <EmptyState icon={Users} title={t("noPeople")} description={t("noPeopleHint")} className="py-6" />
              ) : (
                <ul className="divide-y divide-[var(--border)]">
                  {data.people.map((p) => (
                    <li key={p.id}>
                      <Link href={`/leads/${p.id}`} className="flex items-center gap-3 py-3 hover:opacity-80">
                        <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent">{(p.full_name || "?").slice(0, 1)}</div>
                        <span className="min-w-0 flex-1 truncate text-sm font-medium">{p.full_name || "—"}</span>
                        <span className="text-xs text-subtle">
                          <Phone value={p.phone ?? p.email} />
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle>{t("dealsTitle")}</CardTitle>
              {canEdit && (
                <Button size="sm" variant="secondary" onClick={() => (setDeal(null), setDealOpen(true))}>
                  <Plus /> {td("add")}
                </Button>
              )}
            </CardHeader>
            <CardContent>
              {!data.deals.length ? (
                <EmptyState icon={HandCoins} title={t("noDeals")} description={t("noDealsHint")} className="py-6" />
              ) : (
                <ul className="divide-y divide-[var(--border)]">
                  {data.deals.map((d) => (
                    <li key={d.id}>
                      <button className="flex w-full items-center gap-3 py-3 text-start" onClick={() => canEdit && (setDeal(d), setDealOpen(true))}>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-medium">{d.title}</p>
                          <p className="truncate text-xs text-muted">{d.contact_name ?? "—"}</p>
                        </div>
                        <span className="text-sm font-semibold tabular">{f.sar(d.value_sar)}</span>
                        <Badge tone={STATUS_TONE[d.status]} icon={statusIcon(d.status)}>{td(`statuses.${d.status}`)}</Badge>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
        <Card className="h-fit">
          <CardHeader>
            <CardTitle>{t("details")}</CardTitle>
          </CardHeader>
          <CardContent>
            <dl className="flex flex-col gap-3 text-sm">
              <div className="flex items-center justify-between gap-3">
                <dt className="flex items-center gap-1.5 text-muted">
                  <Globe className="size-4" /> {t("website")}
                </dt>
                <dd className="truncate" dir="ltr">
                  {data.website ? (
                    <a href={/^https?:\/\//.test(data.website) ? data.website : `https://${data.website}`} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline">
                      {data.website}
                    </a>
                  ) : (
                    "—"
                  )}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="flex items-center gap-1.5 text-muted">
                  <PhoneIcon className="size-4" /> {t("phone")}
                </dt>
                <dd>
                  <Phone value={data.phone} />
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="text-muted">{t("added")}</dt>
                <dd>{f.date(data.created_at)}</dd>
              </div>
            </dl>
          </CardContent>
        </Card>
      </div>

      <CompanySheet open={editing} onClose={() => setEditing(false)} company={data} onSaved={reload} />
      <DealSheet open={dealOpen} onClose={() => setDealOpen(false)} deal={deal} stages={stages} onSaved={reload} />
    </div>
  );
}
