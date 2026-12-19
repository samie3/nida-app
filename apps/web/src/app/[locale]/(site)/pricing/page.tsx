import { Check } from "lucide-react";
import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { CtaBand } from "@/components/site/cta-band";
import { Faq } from "@/components/site/faq";
import { JsonLd } from "@/components/site/json-ld";
import { PublicPricing } from "@/components/site/public-pricing";
import { Section, SectionHead } from "@/components/site/section";
import { faqLd, pageMeta, softwareLd } from "@/components/site/seo";
import { fetchPublicPlans } from "@/lib/public-api";

export const revalidate = 300;

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "site.meta" });
  return pageMeta(locale, "/pricing", t("pricingTitle"), t("pricingDescription"));
}

export default async function PricingPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("site");
  const plans = await fetchPublicPlans();
  const faq = [7, 8, 4, 3].map((i) => ({ q: t(`faq.q${i}`), a: t(`faq.a${i}`) }));
  return (
    <>
      <JsonLd data={[softwareLd(locale, t("meta.pricingDescription"), plans), faqLd(faq)]} />
      <div className="relative">
        <div className="hero-glow pointer-events-none absolute inset-0" aria-hidden />
        <Section className="relative pt-16 sm:pt-20">
          <div className="mb-12 flex flex-col items-center gap-3 text-center sm:mb-14 animate-slide-up">
            <p className="text-sm font-semibold text-accent">{t("pricing.eyebrow")}</p>
            <h1 className="text-balance text-4xl font-semibold tracking-tight sm:text-6xl">{t("pricing.title")}</h1>
            <p className="max-w-2xl text-pretty text-lg text-muted">{t("pricing.subtitle")}</p>
          </div>
          <PublicPricing initial={plans} />
          <div className="material mx-auto mt-14 max-w-4xl rounded-[1.75rem] p-6 shadow-card sm:p-8">
            <h2 className="mb-5 text-center text-lg font-semibold">{t("pricing.compare")}</h2>
            <ul className="grid gap-3 sm:grid-cols-2">
              {[1, 2, 3, 4].map((i) => (
                <li key={i} className="flex items-start gap-2.5 text-[15px]">
                  <Check className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
                  {t(`pricing.incl${i}`)}
                </li>
              ))}
            </ul>
          </div>
        </Section>
      </div>
      <Section className="pt-0">
        <SectionHead eyebrow={t("faq.eyebrow")} title={t("faq.title")} />
        <Faq items={faq} />
      </Section>
      <CtaBand />
    </>
  );
}
