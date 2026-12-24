"use client";
import { CalendarCheck, Inbox, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { LocaleSwitch, ThemeSwitch } from "@/components/shell/preferences";
import { usePathname } from "@/i18n/navigation";

/**
 * Sign-in screens. Desktop: a calm brand panel on the start side and the form on the other (like
 * Linear / Stripe). Phones: the form alone. Sign-up keeps its own two-column pitch, so it gets the form
 * area only.
 */
export function AuthFrame({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const withPanel = !pathname.startsWith("/signup");
  return (
    <div className={withPanel ? "min-h-dvh lg:grid lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]" : "min-h-dvh"}>
      {withPanel && <BrandPanel />}
      <div className="flex min-h-dvh flex-col">
        <div className="flex items-center justify-end gap-2 p-4">
          <LocaleSwitch />
          <ThemeSwitch className="w-28" />
        </div>
        <div className="flex flex-1 items-center justify-center px-4 pb-16">{children}</div>
      </div>
    </div>
  );
}

function BrandPanel() {
  const t = useTranslations();
  const points = [
    { icon: ShieldCheck, text: t("authPanel.p1") },
    { icon: Inbox, text: t("authPanel.p2") },
    { icon: CalendarCheck, text: t("authPanel.p3") },
  ];
  return (
    <aside className="bg-brand-gradient relative hidden overflow-hidden p-10 text-white lg:flex lg:flex-col">
      {/* Soft light and a faint dotted texture over the brand gradient. */}
      <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(600px_400px_at_20%_0%,rgb(255_255_255/0.18),transparent_60%)]" />
      <div aria-hidden className="pointer-events-none absolute inset-0 opacity-[0.12] [background-image:radial-gradient(rgb(255_255_255)_1px,transparent_1px)] [background-size:22px_22px]" />
      <div className="relative flex items-center gap-3">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icon.svg" alt="" className="size-10 rounded-xl ring-1 ring-white/25" />
        <span className="text-lg font-semibold tracking-tight">{t("common.appName")}</span>
      </div>
      <div className="relative mt-auto flex max-w-md flex-col gap-8">
        <p className="text-[28px] font-semibold leading-snug tracking-tight">{t("common.tagline")}</p>
        <ul className="flex flex-col gap-4">
          {points.map(({ icon: Icon, text }) => (
            <li key={text} className="flex items-start gap-3 text-[15px] leading-relaxed text-white/90">
              <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-white/15 ring-1 ring-white/20">
                <Icon className="size-4" aria-hidden />
              </span>
              {text}
            </li>
          ))}
        </ul>
      </div>
      <p className="relative mt-10 text-xs text-white/60">© {new Date().getFullYear()} {t("common.appName")}</p>
    </aside>
  );
}
