import {
  ArrowLeft,
  ArrowRight,
  BarChart3,
  Brain,
  CalendarClock,
  Check,
  Database,
  Ear,
  FileCheck2,
  Headphones,
  Lock,
  MessageCircle,
  MessagesSquare,
  MoonStar,
  PhoneOff,
  ShieldCheck,
  Upload,
  Wand2,
  type LucideIcon,
} from "lucide-react";
import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { CallMock } from "@/components/site/call-mock";
import { CtaBand } from "@/components/site/cta-band";
import { DemoForm } from "@/components/site/demo-form";
import { Faq } from "@/components/site/faq";
import { JsonLd } from "@/components/site/json-ld";
import { PublicPricing } from "@/components/site/public-pricing";
import { Section, SectionHead } from "@/components/site/section";
import { SECTOR_ICONS, SITE_SECTORS, sectorSlug } from "@/components/site/sectors";
import { faqLd, organizationLd, pageMeta, softwareLd } from "@/components/site/seo";
import { buttonVariants } from "@/components/ui/button";
import { brandName } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import { fetchPublicPlans } from "@/lib/public-api";
import { cn } from "@/lib/utils";

export const revalidate = 300;

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "site.meta" });
  const brand = brandName(locale);
  // The landing page lives at the site root (/ar, /en); /welcome is its internal address.
  return { ...pageMeta(locale, "", t("title", { brand }), t("description")), title: { absolute: t("title", { brand }) } };
}

const STEPS: { n: string; icon: LucideIcon }[] = [
  { n: "1", icon: Wand2 },
  { n: "2", icon: Upload },
  { n: "3", icon: CalendarClock },
];

const FEATURES: { key: string; icon: LucideIcon; wide?: boolean }[] = [
  // Bento: three rows of four columns on desktop (wide cards take two).
  { key: "calls", icon: Headphones, wide: true },
  { key: "crm", icon: Database },
  { key: "channels", icon: MessageCircle },
  { key: "followups", icon: CalendarClock },
  { key: "prayer", icon: MoonStar },
  { key: "live", icon: Ear, wide: true },
  { key: "memory", icon: Brain, wide: true },
  { key: "reports", icon: BarChart3, wide: true },
];

const TRUST: { key: string; icon: LucideIcon }[] = [
  { key: "pdpl", icon: ShieldCheck },
  { key: "optin", icon: FileCheck2 },
  { key: "disclosure", icon: MessagesSquare },
  { key: "dnc", icon: PhoneOff },
  { key: "hours", icon: MoonStar },
  { key: "hosting", icon: Lock },
];

const FAQ_KEYS = [1, 2, 3, 4, 5, 6, 7, 8];

export default async function LandingPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("site");
  const plans = await fetchPublicPlans();
  const Arrow = locale === "ar" ? ArrowLeft : ArrowRight;
  const faq = FAQ_KEYS.map((i) => ({ q: t(`faq.q${i}`), a: t(`faq.a${i}`) }));

  return (
    <>
      <JsonLd data={[organizationLd(locale), softwareLd(locale, t("meta.description"), plans), faqLd(faq)]} />

      {/* Hero */}
      <div className="relative overflow-hidden">
        <div className="hero-glow pointer-events-none absolute inset-0" aria-hidden />
        <div className="dot-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_top,black,transparent_70%)]" aria-hidden />
        <div className="relative mx-auto grid max-w-6xl items-center gap-14 px-5 pb-20 pt-14 sm:px-8 sm:pt-20 lg:grid-cols-[1.1fr_1fr] lg:pb-28 lg:pt-24">
          <div className="flex flex-col items-center gap-6 text-center lg:items-start lg:text-start animate-slide-up">
            <span className="material inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium text-muted shadow-sm sm:text-sm">
              <span className="size-1.5 rounded-full bg-success" />
              {t("hero.eyebrow")}
            </span>
            <h1 className="text-balance text-[2.6rem] font-semibold leading-[1.1] tracking-tight sm:text-6xl lg:text-[4.1rem]">
              {t("hero.title1")}
              <br />
              <span className="text-gradient">{t("hero.title2")}</span>
            </h1>
            <p className="max-w-xl text-pretty text-lg leading-relaxed text-muted sm:text-xl">{t("hero.subtitle")}</p>
            <div className="flex w-full flex-col gap-3 sm:w-auto sm:flex-row">
              <Link href="/signup" className={cn(buttonVariants({ size: "lg" }), "shadow-lg shadow-[var(--ring)]")}>
                {t("hero.ctaPrimary")}
                <Arrow className="size-4" />
              </Link>
              <Link href="/welcome#how" className={buttonVariants({ size: "lg", variant: "secondary" })}>
                {t("hero.ctaSecondary")}
              </Link>
            </div>
            <ul className="flex flex-wrap justify-center gap-x-5 gap-y-2 text-sm text-muted lg:justify-start">
              {(["trust1", "trust2", "trust3"] as const).map((k) => (
                <li key={k} className="flex items-center gap-1.5">
                  <Check className="size-4 text-success" aria-hidden />
                  {t(`hero.${k}`)}
                </li>
              ))}
            </ul>
          </div>
          <CallMock />
        </div>
      </div>

      {/* How it works */}
      <Section id="how">
        <SectionHead eyebrow={t("how.eyebrow")} title={t("how.title")} subtitle={t("how.subtitle")} />
        <ol className="grid gap-4 md:grid-cols-3">
          {STEPS.map(({ n, icon: Icon }) => (
            <li key={n} className="reveal material relative flex flex-col gap-4 rounded-[1.75rem] p-7 shadow-card">
              <div className="flex items-center justify-between">
                <div className="flex size-12 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                  <Icon className="size-6" aria-hidden />
                </div>
                <span className="text-5xl font-semibold text-border-strong tabular" aria-hidden>
                  {n}
                </span>
              </div>
              <h3 className="text-xl font-semibold tracking-tight">{t(`how.s${n}t`)}</h3>
              <p className="leading-relaxed text-muted">{t(`how.s${n}d`)}</p>
            </li>
          ))}
        </ol>
      </Section>

      {/* Features */}
      <div className="border-y border-border bg-surface-muted/50">
        <Section id="features">
          <SectionHead eyebrow={t("features.eyebrow")} title={t("features.title")} subtitle={t("features.subtitle")} />
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map(({ key, icon: Icon, wide }) => (
              <div
                key={key}
                className={cn(
                  "reveal material flex flex-col gap-3 rounded-[1.5rem] p-6 shadow-card transition hover:-translate-y-0.5",
                  wide && "lg:col-span-2",
                )}
              >
                <div className="flex size-11 items-center justify-center rounded-2xl bg-brand-gradient text-white shadow-sm">
                  <Icon className="size-5" aria-hidden />
                </div>
                <h3 className="text-lg font-semibold tracking-tight">{t(`features.${key}_t`)}</h3>
                <p className="text-pretty leading-relaxed text-muted">{t(`features.${key}_d`)}</p>
              </div>
            ))}
          </div>
        </Section>
      </div>

      {/* Sectors */}
      <Section id="sectors">
        <SectionHead eyebrow={t("sectors.eyebrow")} title={t("sectors.title")} subtitle={t("sectors.subtitle")} />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {SITE_SECTORS.map((s) => {
            const Icon = SECTOR_ICONS[s];
            return (
              <Link
                key={s}
                href={`/sectors/${sectorSlug(s)}`}
                className="reveal material group flex flex-col gap-3 rounded-[1.5rem] p-6 shadow-card transition hover:-translate-y-0.5 hover:ring-2 hover:ring-accent/40"
              >
                <div className="flex items-center gap-3">
                  <div className="flex size-11 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                    <Icon className="size-5" aria-hidden />
                  </div>
                  <h3 className="text-lg font-semibold">{t(`sector.${s}.name`)}</h3>
                </div>
                <p className="flex-1 text-pretty leading-relaxed text-muted">{t(`sector.${s}.title`)}</p>
                <span className="inline-flex items-center gap-1 text-sm font-medium text-accent">
                  {t("sectors.cta")}
                  <Arrow className="size-4 transition-transform group-hover:translate-x-0.5 rtl:group-hover:-translate-x-0.5" />
                </span>
              </Link>
            );
          })}
          <Link
            href={{ pathname: "/signup", query: { sector: "general" } }}
            className="reveal group flex flex-col gap-3 rounded-[1.5rem] border border-dashed border-border-strong p-6 transition hover:border-accent hover:bg-accent-soft"
          >
            <h3 className="text-lg font-semibold">{t("sectors.otherTitle")}</h3>
            <p className="flex-1 text-pretty leading-relaxed text-muted">{t("sectors.otherBody")}</p>
            <span className="inline-flex items-center gap-1 text-sm font-medium text-accent">
              {t("sectors.otherCta")}
              <Arrow className="size-4" />
            </span>
          </Link>
        </div>
      </Section>

      {/* Pricing */}
      <div className="border-y border-border bg-surface-muted/50">
        <Section id="pricing">
          <SectionHead eyebrow={t("pricing.eyebrow")} title={t("pricing.title")} subtitle={t("pricing.subtitle")} />
          <PublicPricing initial={plans} />
        </Section>
      </div>

      {/* Trust & compliance */}
      <Section id="trust">
        <SectionHead eyebrow={t("trust.eyebrow")} title={t("trust.title")} subtitle={t("trust.subtitle")} />
        <div className="grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
          {TRUST.map(({ key, icon: Icon }) => (
            <div key={key} className="reveal flex gap-4">
              <div className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-success-soft text-success">
                <Icon className="size-5" aria-hidden />
              </div>
              <div className="flex flex-col gap-1">
                <h3 className="font-semibold">{t(`trust.${key}_t`)}</h3>
                <p className="text-pretty text-sm leading-relaxed text-muted">{t(`trust.${key}_d`)}</p>
              </div>
            </div>
          ))}
        </div>
      </Section>

      {/* FAQ */}
      <div className="border-y border-border bg-surface-muted/50">
        <Section id="faq">
          <SectionHead eyebrow={t("faq.eyebrow")} title={t("faq.title")} />
          <Faq items={faq} />
        </Section>
      </div>

      {/* Demo */}
      <Section id="demo">
        <div className="grid items-start gap-10 lg:grid-cols-[1fr_1.2fr]">
          <SectionHead eyebrow={t("demo.eyebrow")} title={t("demo.title")} subtitle={t("demo.subtitle")} center={false} />
          <div className="material rounded-[1.75rem] p-6 shadow-card sm:p-8">
            <DemoForm />
          </div>
        </div>
      </Section>

      <CtaBand />
    </>
  );
}
