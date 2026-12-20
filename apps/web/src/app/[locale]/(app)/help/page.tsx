"use client";
import { ChevronLeft, ChevronRight, LifeBuoy, Mail, Search } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { ARTICLES, localize } from "@/components/help/articles";
import { HELP_ICONS } from "@/components/help/icons";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { brand } from "@/config/brand";
import { Link } from "@/i18n/navigation";

/** Help center: short, task-based guides in Arabic and English. */
export default function HelpPage() {
  const t = useTranslations("help");
  const tc = useTranslations("common");
  const locale = useLocale();
  const [q, setQ] = React.useState("");
  const Chevron = locale === "ar" ? ChevronLeft : ChevronRight;
  const articles = ARTICLES.map((a) => localize(a, locale, tc("appName")));
  const needle = q.trim().toLowerCase();
  const shown = needle
    ? articles.filter((a) =>
        [a.title, a.summary, ...a.blocks.flatMap((b) => [b.h, b.p, b.tip, ...(b.steps ?? []), ...(b.bullets ?? [])])]
          .filter(Boolean)
          .some((s) => s!.toLowerCase().includes(needle)),
      )
    : articles;

  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <Card className="mb-5 p-3">
        <div className="relative">
          <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-subtle" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={t("search")} className="ps-9" />
        </div>
      </Card>
      {!shown.length ? (
        <Card>
          <EmptyState icon={Search} title={t("noMatchTitle")} description={t("noMatchBody")} />
        </Card>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((a) => {
            const Icon = HELP_ICONS[a.icon];
            return (
              <Link key={a.slug} href={`/help/${a.slug}`} className="group">
                <Card className="flex h-full items-start gap-4 p-5 transition group-hover:-translate-y-0.5 group-hover:shadow-lg">
                  <div className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                    <Icon className="size-5" />
                  </div>
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <p className="font-semibold">{a.title}</p>
                    <p className="text-sm text-muted">{a.summary}</p>
                  </div>
                  <Chevron className="mt-1 size-4 shrink-0 text-subtle transition group-hover:text-accent" />
                </Card>
              </Link>
            );
          })}
        </div>
      )}
      <Card className="mt-6 flex flex-col items-start gap-3 p-5 sm:flex-row sm:items-center">
        <LifeBuoy className="size-6 text-accent" />
        <div className="flex-1">
          <p className="font-semibold">{t("contactTitle")}</p>
          <p className="text-sm text-muted">{t("contactBody")}</p>
        </div>
        {brand.contact.email && (
          <a href={`mailto:${brand.contact.email}`} className="flex items-center gap-2 text-sm font-medium text-accent hover:underline" dir="ltr">
            <Mail className="size-4" /> {brand.contact.email}
          </a>
        )}
      </Card>
    </>
  );
}
