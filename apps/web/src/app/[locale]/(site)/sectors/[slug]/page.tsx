import { ArrowLeft, ArrowRight, CalendarCheck } from "lucide-react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { CtaBand } from "@/components/site/cta-band";
import { JsonLd } from "@/components/site/json-ld";
import { Section } from "@/components/site/section";
import { SECTOR_ICONS, SITE_SECTORS, sectorFromSlug, sectorSlug } from "@/components/site/sectors";
import { pageMeta, siteUrl } from "@/components/site/seo";
import { buttonVariants } from "@/components/ui/button";
import { brandName } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { cn } from "@/lib/utils";

type Props = { params: Promise<{ locale: string; slug: string }> };

export function generateStaticParams() {
  return routing.locales.flatMap((locale) => SITE_SECTORS.map((s) => ({ locale, slug: sectorSlug(s) })));
}
export const dynamicParams = false;

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale, slug } = await params;
  const sector = sectorFromSlug(slug);
  if (!sector) return {};
  const t = await getTranslations({ locale, namespace: "site" });
  return pageMeta(locale, `/sectors/${slug}`, t(`sector.${sector}.name`), t(`sector.${sector}.subtitle`));
}

export default async function SectorPage({ params }: Props) {
  const { locale, slug } = await params;
  const sector = sectorFromSlug(slug);
  if (!sector) notFound();
  setRequestLocale(locale);
  const t = await getTranslations("site");
  const Icon = SECTOR_ICONS[sector];
  const Arrow = locale === "ar" ? ArrowLeft : ArrowRight;
  const k = (key: string) => t(`sector.${sector}.${key}`);
  const name = k("name");
  return (
    <>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "Service",
          name: `${brandName(locale)} · ${name}`,
          description: k("subtitle"),
          provider: { "@type": "Organization", name: brandName(locale), url: siteUrl(`/${locale}`) },
          areaServed: "SA",
          url: siteUrl(`/${locale}/sectors/${slug}`),
        }}
      />
      <div className="relative overflow-hidden">
        <div className="hero-glow pointer-events-none absolute inset-0" aria-hidden />
        <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-5 pb-16 pt-14 sm:px-8 sm:pt-20 lg:grid-cols-[1.15fr_1fr]">
          <div className="flex flex-col items-start gap-5 animate-slide-up">
            <nav aria-label="breadcrumb" className="text-sm text-muted">
              <Link href="/welcome#sectors" className="hover:text-fg">
                {t("nav.sectors")}
              </Link>
              <span className="mx-2 text-subtle">/</span>
              <span className="text-fg">{name}</span>
            </nav>
            <div className="flex size-14 items-center justify-center rounded-2xl bg-brand-gradient text-white shadow-lg">
              <Icon className="size-7" aria-hidden />
            </div>
            <h1 className="text-balance text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">{k("title")}</h1>
            <p className="max-w-xl text-pretty text-lg leading-relaxed text-muted">{k("subtitle")}</p>
            <div className="flex w-full flex-col gap-3 sm:w-auto sm:flex-row">
              <Link href={{ pathname: "/signup", query: { sector } }} className={buttonVariants({ size: "lg" })}>
                {t("sectors.startWith", { sector: name })}
                <Arrow className="size-4" />
              </Link>
              <Link href="/welcome#demo" className={buttonVariants({ size: "lg", variant: "secondary" })}>
                {t("nav.demo")}
              </Link>
            </div>
          </div>
          {/* Sample call */}
          <div className="material mx-auto w-full max-w-md rounded-[2rem] p-5 shadow-2xl" aria-label={t("sectors.sample")}>
            <p className="mb-4 flex items-center gap-2 text-sm font-medium text-muted">
              <span className="relative flex size-2">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-success opacity-60" />
                <span className="relative inline-flex size-2 rounded-full bg-success" />
              </span>
              {t("sectors.sample")}
            </p>
            <div className="flex flex-col gap-3 text-sm">
              {[
                { who: t("mock.you"), text: k("ai1"), ai: true },
                { who: t("mock.customer"), text: k("c1"), ai: false },
                { who: t("mock.you"), text: k("ai2"), ai: true },
              ].map((m, i) => (
                <div key={i} className={cn("bubble flex flex-col gap-1", m.ai ? "items-start" : "items-end")} style={{ animationDelay: `${i * 350}ms` }}>
                  <span className="px-1 text-[11px] text-subtle">{m.who}</span>
                  <p
                    className={cn(
                      "max-w-[88%] rounded-2xl px-3.5 py-2.5 leading-relaxed",
                      m.ai ? "rounded-ss-md bg-accent-soft" : "rounded-se-md bg-surface-muted",
                    )}
                  >
                    {m.text}
                  </p>
                </div>
              ))}
              <div className="bubble mt-1 flex items-center gap-2 rounded-2xl bg-success-soft px-3.5 py-2.5 text-[13px] font-medium text-success" style={{ animationDelay: "1050ms" }}>
                <CalendarCheck className="size-4 shrink-0" aria-hidden />
                {t("mock.outcome")}
              </div>
            </div>
          </div>
        </div>
      </div>

      <Section className="pt-6">
        <h2 className="mb-8 text-2xl font-semibold tracking-tight sm:text-3xl">{t("sectors.useCases")}</h2>
        <div className="grid gap-4 md:grid-cols-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="reveal material flex flex-col gap-2 rounded-[1.5rem] p-6 shadow-card">
              <span className="text-sm font-semibold text-accent tabular">0{i}</span>
              <h3 className="text-lg font-semibold">{k(`u${i}t`)}</h3>
              <p className="leading-relaxed text-muted">{k(`u${i}d`)}</p>
            </div>
          ))}
        </div>
      </Section>

      <Section className="pt-0">
        <h2 className="mb-6 text-xl font-semibold">{t("sectors.others")}</h2>
        <div className="flex flex-wrap gap-2">
          {SITE_SECTORS.filter((s) => s !== sector).map((s) => {
            const I = SECTOR_ICONS[s];
            return (
              <Link
                key={s}
                href={`/sectors/${sectorSlug(s)}`}
                className="material inline-flex items-center gap-2 rounded-full px-4 py-2 text-sm shadow-sm transition hover:text-accent"
              >
                <I className="size-4" aria-hidden />
                {t(`sector.${s}.name`)}
              </Link>
            );
          })}
        </div>
      </Section>
      <CtaBand />
    </>
  );
}
