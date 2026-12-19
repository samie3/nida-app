import { Menu } from "lucide-react";
import { getLocale, getTranslations } from "next-intl/server";
import { LocaleSwitch, ThemeSwitch } from "@/components/shell/preferences";
import { buttonVariants } from "@/components/ui/button";
import { brand, brandName } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/utils";

const ANCHORS = ["how", "features", "sectors", "pricing", "faq"] as const;

export async function SiteHeader() {
  const t = await getTranslations("site.nav");
  const locale = await getLocale();
  const href = (a: (typeof ANCHORS)[number]) => (a === "pricing" ? "/pricing" : `/welcome#${a}`);
  return (
    <header className="material sticky top-0 z-40 border-x-0 border-t-0 pt-[env(safe-area-inset-top)]">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:start-3 focus:top-3 focus:rounded-lg focus:bg-surface-solid focus:px-3 focus:py-2">
        {t("skip")}
      </a>
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-5 sm:px-8">
        <Link href="/welcome" className="flex items-center gap-2.5" aria-label={brandName(locale)}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={brand.logo} alt="" width={32} height={32} className="size-8 rounded-[10px] shadow-sm" />
          <span className="text-[15px] font-semibold tracking-tight">{brandName(locale)}</span>
        </Link>
        <nav className="hidden items-center gap-1 lg:flex" aria-label={t("menu")}>
          {ANCHORS.map((a) => (
            <Link key={a} href={href(a)} className="rounded-lg px-3 py-2 text-sm text-muted transition hover:text-fg">
              {t(a)}
            </Link>
          ))}
        </nav>
        <div className="hidden items-center gap-2 lg:flex">
          <LocaleSwitch />
          <Link href="/login" className={buttonVariants({ variant: "ghost", size: "sm" })}>
            {t("login")}
          </Link>
          <Link href="/signup" className={buttonVariants({ size: "sm" })}>
            {t("start")}
          </Link>
        </div>
        {/* Phone menu: native <details>, no JavaScript needed. */}
        <details className="group relative lg:hidden">
          <summary aria-label={t("menu")} className="rounded-xl p-2 text-muted transition hover:bg-surface-muted">
            <Menu className="size-5" />
          </summary>
          <div className="absolute end-0 top-12 z-50 flex w-[min(86vw,320px)] flex-col gap-1 rounded-3xl bg-surface-solid p-3 shadow-2xl ring-1 ring-border animate-slide-up">
            {ANCHORS.map((a) => (
              <Link key={a} href={href(a)} className="rounded-xl px-3 py-2.5 text-[15px] hover:bg-surface-muted">
                {t(a)}
              </Link>
            ))}
            <div className="my-2 h-px bg-border" />
            <div className="flex items-center gap-2">
              <ThemeSwitch className="flex-1" />
              <LocaleSwitch />
            </div>
            <Link href="/login" className={cn(buttonVariants({ variant: "secondary" }), "mt-2")}>
              {t("login")}
            </Link>
            <Link href="/signup" className={buttonVariants()}>
              {t("start")}
            </Link>
          </div>
        </details>
      </div>
    </header>
  );
}
