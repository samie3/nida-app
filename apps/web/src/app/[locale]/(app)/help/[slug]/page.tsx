"use client";
import { ArrowLeft, ArrowRight, Lightbulb } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import { ARTICLES, localize } from "@/components/help/articles";
import { HELP_ICONS } from "@/components/help/icons";
import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Link } from "@/i18n/navigation";

export default function HelpArticlePage() {
  const { slug } = useParams<{ slug: string }>();
  const t = useTranslations("help");
  const tc = useTranslations("common");
  const locale = useLocale();
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;
  const Forward = locale === "ar" ? ArrowLeft : ArrowRight;
  const index = ARTICLES.findIndex((a) => a.slug === slug);
  if (index < 0)
    return (
      <Card>
        <EmptyState icon={Lightbulb} title={t("notFound")} action={<Link href="/help" className={buttonVariants({ variant: "secondary" })}>{t("backToHelp")}</Link>} />
      </Card>
    );
  const a = localize(ARTICLES[index], locale, tc("appName"));
  const next = ARTICLES[index + 1] ? localize(ARTICLES[index + 1], locale, tc("appName")) : null;
  const Icon = HELP_ICONS[a.icon];

  return (
    <article className="mx-auto flex max-w-3xl flex-col gap-5">
      <Link href="/help" className="flex w-fit items-center gap-1.5 text-sm text-muted hover:text-fg">
        <Back className="size-4" /> {t("title")}
      </Link>
      <header className="flex items-start gap-4 animate-slide-up">
        <div className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
          <Icon className="size-6" />
        </div>
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-[1.75rem]">{a.title}</h1>
          <p className="text-muted">{a.summary}</p>
        </div>
      </header>
      <Card className="flex flex-col gap-6 p-5 sm:p-7">
        {a.blocks.map((b, i) => (
          <section key={i} className="flex flex-col gap-2.5">
            {b.h && <h2 className="text-lg font-semibold">{b.h}</h2>}
            {b.p && <p className="leading-relaxed text-fg/90">{b.p}</p>}
            {b.steps && (
              <ol className="flex flex-col gap-2.5">
                {b.steps.map((s, j) => (
                  <li key={j} className="flex gap-3">
                    <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-accent text-xs font-semibold text-accent-fg tabular">{(j + 1).toLocaleString(locale === "ar" ? "ar-SA" : "en")}</span>
                    <span className="leading-relaxed">{s}</span>
                  </li>
                ))}
              </ol>
            )}
            {b.bullets && (
              <ul className="flex list-disc flex-col gap-2 ps-5 leading-relaxed marker:text-accent">
                {b.bullets.map((s, j) => (
                  <li key={j}>{s}</li>
                ))}
              </ul>
            )}
            {b.tip && (
              <p className="flex items-start gap-2.5 rounded-2xl bg-accent-soft p-3.5 text-sm text-fg">
                <Lightbulb className="mt-0.5 size-4 shrink-0 text-accent" /> {b.tip}
              </p>
            )}
          </section>
        ))}
      </Card>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        {a.link ? (
          <Link href={a.link.href} className={buttonVariants()}>
            {a.link.label}
          </Link>
        ) : (
          <span />
        )}
        {next && (
          <Link href={`/help/${next.slug}`} className="flex items-center gap-1.5 text-sm text-muted hover:text-fg">
            {t("next")}: {next.title} <Forward className="size-4" />
          </Link>
        )}
      </div>
    </article>
  );
}
