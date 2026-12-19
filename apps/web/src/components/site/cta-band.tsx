import { ArrowLeft, ArrowRight } from "lucide-react";
import { getLocale, getTranslations } from "next-intl/server";
import { buttonVariants } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/utils";

export async function CtaBand() {
  const t = await getTranslations("site");
  const Arrow = (await getLocale()) === "ar" ? ArrowLeft : ArrowRight;
  return (
    <section className="mx-auto w-full max-w-6xl px-5 pb-24 sm:px-8">
      <div className="reveal relative overflow-hidden rounded-[2rem] bg-brand-gradient px-6 py-14 text-center text-white shadow-2xl sm:px-12 sm:py-20">
        <div className="dot-grid absolute inset-0 opacity-20" aria-hidden />
        <div className="relative mx-auto flex max-w-2xl flex-col items-center gap-5">
          <h2 className="text-balance text-3xl font-semibold tracking-tight sm:text-5xl">{t("cta.title")}</h2>
          <p className="text-pretty text-base text-white/85 sm:text-lg">{t("cta.subtitle")}</p>
          <div className="mt-2 flex flex-col gap-3 sm:flex-row">
            <Link
              href="/signup"
              className={cn(buttonVariants({ size: "lg" }), "bg-white text-[#0b1730] hover:bg-white/90")}
            >
              {t("nav.start")}
              <Arrow className="size-4" />
            </Link>
            <Link
              href="/welcome#demo"
              className={cn(buttonVariants({ size: "lg", variant: "ghost" }), "text-white ring-1 ring-white/40 hover:bg-white/10 hover:text-white")}
            >
              {t("nav.demo")}
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}
