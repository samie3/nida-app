import { getLocale, getTranslations } from "next-intl/server";
import { ThemeSwitch } from "@/components/shell/preferences";
import { brand, brandName } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import { SITE_SECTORS, sectorSlug } from "./sectors";

export async function SiteFooter() {
  const t = await getTranslations("site");
  const locale = await getLocale();
  const name = brandName(locale);
  return (
    <footer className="border-t border-border">
      <div className="mx-auto grid max-w-6xl gap-10 px-5 py-14 sm:px-8 md:grid-cols-[1.5fr_1fr_1fr_1fr]">
        <div className="flex flex-col gap-3">
          <div className="flex items-center gap-2.5">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={brand.logo} alt="" width={28} height={28} className="size-7 rounded-lg" />
            <span className="font-semibold">{name}</span>
          </div>
          <p className="max-w-xs text-sm text-muted">{t("footer.tagline")}</p>
          <ThemeSwitch className="mt-2 w-32" />
        </div>
        <div className="flex flex-col gap-2 text-sm">
          <p className="font-semibold">{t("footer.product")}</p>
          <Link href="/welcome#how" className="text-muted hover:text-fg">{t("nav.how")}</Link>
          <Link href="/welcome#features" className="text-muted hover:text-fg">{t("nav.features")}</Link>
          <Link href="/pricing" className="text-muted hover:text-fg">{t("nav.pricing")}</Link>
          <Link href="/welcome#faq" className="text-muted hover:text-fg">{t("nav.faq")}</Link>
        </div>
        <div className="flex flex-col gap-2 text-sm">
          <p className="font-semibold">{t("nav.sectors")}</p>
          {SITE_SECTORS.slice(0, 5).map((s) => (
            <Link key={s} href={`/sectors/${sectorSlug(s)}`} className="text-muted hover:text-fg">
              {t(`sector.${s}.name`)}
            </Link>
          ))}
        </div>
        <div className="flex flex-col gap-2 text-sm">
          <p className="font-semibold">{t("footer.contact")}</p>
          {brand.contact.email && (
            <a href={`mailto:${brand.contact.email}`} className="text-muted hover:text-fg" dir="ltr">
              {brand.contact.email}
            </a>
          )}
          {brand.contact.whatsapp && (
            <a href={`https://wa.me/${brand.contact.whatsapp}`} className="text-muted hover:text-fg" rel="noopener">
              WhatsApp
            </a>
          )}
          <span className="text-muted">{brand.contact.city[locale === "ar" ? "ar" : "en"]}</span>
          <Link href="/health" className="text-muted hover:text-fg">{t("footer.status")}</Link>
        </div>
      </div>
      <div className="mx-auto flex max-w-6xl flex-col gap-2 border-t border-border px-5 py-6 text-xs text-subtle sm:flex-row sm:justify-between sm:px-8">
        <p>{t("footer.rights", { year: new Date().getFullYear(), brand: name })}</p>
        <p>{t("footer.madeIn")}</p>
      </div>
    </footer>
  );
}
