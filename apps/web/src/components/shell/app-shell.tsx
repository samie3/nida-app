"use client";
import { LifeBuoy, LogOut, Settings, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Link, usePathname } from "@/i18n/navigation";
import { api, type Me } from "@/lib/api";
import { cn } from "@/lib/utils";
import { locate, navFor, pageActive, type NavSection } from "./nav";
import { AccountBanners } from "./banners";
import { LocaleSwitch, ThemeSwitch } from "./preferences";
import { NotificationBell } from "./notifications";
import { TitleShownByTabs } from "@/components/ui/page-header";

function Logo({ withName }: { withName?: boolean }) {
  const t = useTranslations("common");
  return (
    <Link href="/" className="flex items-center gap-2.5" aria-label={t("appName")}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/icon.svg" alt="" className="size-9 rounded-[11px] shadow-sm" />
      {withName && <span className="text-[15px] font-semibold tracking-tight">{t("appName")}</span>}
    </Link>
  );
}

/** Desktop rail: one icon per section, short label under it, full name as a tooltip. */
function RailItem({ s, active }: { s: NavSection; active: boolean }) {
  const t = useTranslations("nav");
  return (
    <Link
      href={s.pages[0].href}
      aria-current={active ? "page" : undefined}
      aria-label={t(`full.${s.key}`)}
      data-tip={t(`full.${s.key}`)}
      className={cn(
        "flex w-full flex-col items-center gap-1 rounded-xl px-1 py-2 text-[11px] leading-tight transition-colors",
        active ? "bg-accent-soft font-semibold text-accent" : "text-muted hover:bg-surface-muted hover:text-fg",
      )}
    >
      <s.icon className="size-5" aria-hidden />
      <span className="max-w-full truncate">{t(`short.${s.key}`)}</span>
    </Link>
  );
}

function useLogout() {
  const [busy, setBusy] = React.useState(false);
  const logout = async () => {
    setBusy(true);
    await api("/auth/logout", { method: "POST" }).catch(() => null);
    window.location.replace(window.location.pathname.split("/").slice(0, 2).join("/") + "/login");
  };
  return { busy, logout };
}

/** Avatar button that opens a small menu: who is signed in, appearance, language, help, sign out. */
function AccountMenu({ me, placement }: { me: Me; placement: "rail" | "top" }) {
  const t = useTranslations();
  const [open, setOpen] = React.useState(false);
  const { busy, logout } = useLogout();
  const ref = React.useRef<HTMLDivElement>(null);
  const pathname = usePathname();
  // eslint-disable-next-line react-hooks/set-state-in-effect -- close after navigation
  React.useEffect(() => setOpen(false), [pathname]);
  React.useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const name = me.user.full_name || me.user.email;
  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={t("shell.account")}
        data-tip={placement === "rail" ? name : undefined}
        className="flex size-9 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent ring-accent/40 transition hover:ring-2"
      >
        {name.trim().slice(0, 1).toUpperCase()}
      </button>
      {open && (
        <div
          role="menu"
          className={cn(
            "absolute z-50 flex w-72 flex-col gap-3 rounded-2xl border border-border bg-surface-solid p-3 shadow-2xl animate-fade-in",
            placement === "rail" ? "bottom-0 start-full ms-3" : "end-0 top-full mt-2",
          )}
        >
          <div className="min-w-0 px-1">
            <p className="truncate text-sm font-medium">{name}</p>
            <p className="truncate text-xs text-subtle">
              {me.org.name} · {t(`roles.${me.user.role}`)}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <ThemeSwitch className="flex-1" />
            <LocaleSwitch className="px-2" />
          </div>
          <div className="flex flex-col border-t border-border pt-2">
            <Link href="/help" role="menuitem" className="flex items-center gap-3 rounded-xl px-2 py-2 text-sm text-muted hover:bg-surface-muted hover:text-fg">
              <LifeBuoy className="size-4" aria-hidden /> {t("nav.help")}
            </Link>
            {me.user.is_platform_owner && (
              <Link href="/console" role="menuitem" className="flex items-center gap-3 rounded-xl px-2 py-2 text-sm text-muted hover:bg-surface-muted hover:text-fg">
                <ShieldCheck className="size-4" aria-hidden /> {t("nav.owner")}
              </Link>
            )}
            <button
              role="menuitem"
              onClick={logout}
              disabled={busy}
              className="flex items-center gap-3 rounded-xl px-2 py-2 text-start text-sm text-muted hover:bg-danger-soft hover:text-danger"
            >
              <LogOut className="size-4 rtl:-scale-x-100" aria-hidden /> {t("shell.logout")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** The pages of the current section, as link tabs under the page title. */
function SectionTabs({ section }: { section: NavSection }) {
  const t = useTranslations("nav");
  const pathname = usePathname();
  if (section.pages.length < 2) return null;
  return (
    <nav aria-label={t(`full.${section.key}`)} className="-mx-4 mb-5 overflow-x-auto px-4 sm:mx-0 sm:px-0">
      <div className="inline-flex min-w-max gap-1 border-b border-border">
        {section.pages.map((p) => {
          const active = pageActive(pathname, p);
          return (
            <Link
              key={p.key}
              href={p.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "-mb-px flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm transition-colors",
                active ? "border-accent font-medium text-fg" : "border-transparent text-muted hover:text-fg",
              )}
            >
              <p.icon className={cn("size-4", active && "text-accent")} aria-hidden />
              {t(p.key)}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}

export function AppShell({ me, children }: { me: Me; children: React.ReactNode }) {
  const t = useTranslations("nav");
  const pathname = usePathname();
  const sections = navFor(me);
  const { section, page } = locate(sections, pathname);
  // The section tabs already name a section's top-level page, so its own title is not repeated.
  const titleInTabs = !!section && section.pages.length > 1 && !!page && (pathname === page.href || (page.alias ?? []).includes(pathname));

  // The onboarding wizard is a focused, full-screen flow without the navigation.
  if (pathname.startsWith("/onboarding")) return <>{children}</>;

  const main = sections.filter((s) => !s.foot);
  const setup = sections.find((s) => s.key === "setup");
  return (
    <div className="min-h-dvh lg:flex">
      {/* Desktop rail */}
      <aside className="material sticky top-0 z-30 hidden h-dvh w-[84px] shrink-0 flex-col items-center gap-4 border-y-0 border-s-0 px-2 py-4 lg:flex">
        <Logo />
        <nav aria-label={t("label")} className="flex w-full flex-1 flex-col gap-1 overflow-y-auto">
          {main.map((s) => (
            <RailItem key={s.key} s={s} active={section?.key === s.key} />
          ))}
        </nav>
        <div className="flex flex-col items-center gap-2">
          <NotificationBell />
          <AccountMenu me={me} placement="rail" />
        </div>
      </aside>

      {/* Phone top bar */}
      <header className="material sticky top-0 z-40 flex items-center justify-between border-x-0 border-t-0 px-4 py-2.5 pt-[max(0.625rem,env(safe-area-inset-top))] lg:hidden">
        <Logo withName />
        <div className="flex items-center gap-1">
          <NotificationBell />
          {setup && (
            <Link
              href={setup.pages[0].href}
              aria-label={t("full.setup")}
              aria-current={section?.key === "setup" ? "page" : undefined}
              className={cn("rounded-lg p-2 transition hover:bg-surface-muted", section?.key === "setup" ? "text-accent" : "text-muted")}
            >
              <Settings className="size-5" />
            </Link>
          )}
          <AccountMenu me={me} placement="top" />
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 pb-[calc(5rem+env(safe-area-inset-bottom))] pt-4 sm:px-6 lg:px-10 lg:pb-8 lg:pt-6">
        <AccountBanners me={me} />
        {section && <SectionTabs section={section} />}
        <TitleShownByTabs.Provider value={titleInTabs}>{children}</TitleShownByTabs.Provider>
      </main>

      {/* Phone bottom bar */}
      <nav
        aria-label={t("label")}
        className="material fixed inset-x-0 bottom-0 z-40 grid grid-cols-5 border-x-0 border-b-0 px-1 pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        {main
          .filter((s) => s.mobile)
          .map((s) => {
            const active = section?.key === s.key;
            return (
              <Link
                key={s.key}
                href={s.pages[0].href}
                aria-current={active ? "page" : undefined}
                className={cn("flex flex-col items-center gap-0.5 py-2 text-[11px]", active ? "font-semibold text-accent" : "text-muted")}
              >
                <s.icon className="size-5" aria-hidden />
                <span className="max-w-full truncate px-0.5">{t(`short.${s.key}`)}</span>
              </Link>
            );
          })}
      </nav>
    </div>
  );
}
