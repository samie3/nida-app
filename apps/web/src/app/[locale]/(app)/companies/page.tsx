"use client";
import { Building2, Globe, Plus, Search } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { CompanySheet } from "@/components/crm/company-sheet";
import type { Company } from "@/components/crm/types";
import { useCan } from "@/components/shell/me-context";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { Link, useRouter } from "@/i18n/navigation";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

export default function CompaniesPage() {
  const t = useTranslations("crm.companies");
  const tb = useTranslations("crm.board");
  const f = useFormat();
  const router = useRouter();
  const canEdit = useCan("agent");
  const errorText = useErrorText();
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [adding, setAdding] = React.useState(false);
  React.useEffect(() => {
    const id = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(id);
  }, [q]);
  const { data, loading, error, reload } = useApi<Company[]>(`/crm/companies?${new URLSearchParams({ q: debounced })}`);

  return (
    <>
      <PageHeader
        title={t("title")}
        description={data ? t("count", { n: f.number(data.length), count: data.length }) : t("subtitle")}
        actions={
          canEdit && (
            <Button onClick={() => setAdding(true)}>
              <Plus /> {t("add")}
            </Button>
          )
        }
      />
      <Card className="mb-4 p-3">
        <div className="relative">
          <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-subtle" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
        </div>
      </Card>

      {error && !data ? (
        <Card>
          <EmptyState icon={Building2} title={t("errorTitle")} description={errorText(error)} action={<Button onClick={reload}>{tb("retry")}</Button>} />
        </Card>
      ) : loading && !data ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-32 rounded-3xl" />
          ))}
        </div>
      ) : !data?.length ? (
        <Card>
          {debounced ? (
            <EmptyState icon={Search} title={t("noMatchTitle")} description={t("noMatchBody")} />
          ) : (
            <EmptyState
              icon={Building2}
              title={t("emptyTitle")}
              description={t("emptyBody")}
              action={
                canEdit && (
                  <Button onClick={() => setAdding(true)}>
                    <Plus /> {t("add")}
                  </Button>
                )
              }
            />
          )}
        </Card>
      ) : (
        <div className={cn("grid gap-3 sm:grid-cols-2 xl:grid-cols-3 transition-opacity", loading && "opacity-60")}>
          {data.map((c) => (
            <Link key={c.id} href={`/companies/${c.id}`} className="group">
              <Card className="flex h-full flex-col gap-3 p-4 transition group-hover:-translate-y-0.5 group-hover:shadow-lg">
                <div className="flex items-center gap-3">
                  <div className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-base font-semibold text-accent">
                    {c.name.slice(0, 1)}
                  </div>
                  <div className="min-w-0">
                    <p className="truncate font-semibold">{c.name}</p>
                    <p className="truncate text-xs text-muted">{c.industry || t("noIndustry")}</p>
                  </div>
                </div>
                {c.website && (
                  <p className="flex items-center gap-1.5 truncate text-xs text-subtle" dir="ltr">
                    <Globe className="size-3.5 shrink-0" /> {c.website}
                  </p>
                )}
                <div className="mt-auto grid grid-cols-3 gap-2 border-t border-border pt-3 text-center">
                  <div>
                    <p className="text-base font-semibold tabular">{f.number(c.contacts)}</p>
                    <p className="text-[11px] text-subtle">{t("people")}</p>
                  </div>
                  <div>
                    <p className="text-base font-semibold tabular">{f.number(c.open_deals)}</p>
                    <p className="text-[11px] text-subtle">{t("openDeals")}</p>
                  </div>
                  <div>
                    <p className="truncate text-base font-semibold tabular">{f.sar(c.open_value)}</p>
                    <p className="text-[11px] text-subtle">{t("pipelineValue")}</p>
                  </div>
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}
      <CompanySheet open={adding} onClose={() => setAdding(false)} company={null} onSaved={(id) => router.push(`/companies/${id}`)} />
    </>
  );
}
