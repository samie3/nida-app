"use client";
import { ChevronsUpDown, LifeBuoy, LogOut, PanelLeftClose, PanelLeftOpen, Settings, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Link, usePathname } from "@/i18n/navigation";
import { api, type Me } from "@/lib/api";
import { cn } from "@/lib/utils";
import { locate, navFor, pageActive, type NavSection } from "./nav";
import { AccountBanners } from "./banners";
import { LocaleSwitch, ThemeSwitch } from "./preferences";
import { NotificationBell } from "./notifications";
import { PaletteHost, SearchButton } from "./palette-host";
import { TitleShownByTabs } from "@/components/ui/page-header";

function Logo({ withName, org }: { withName?: boolean; org?: string }) {
  const t = useTranslations("common");
  return (
    <Link href="/" className="flex min-w-0 items-center gap-2.5" aria-label={t("appName")}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/icon.svg" alt="" className="size-8 shrink-0 rounded-[9px] shadow-card" />
      {withName && (
        <span className="flex min-w-0 flex-col leading-tight">
          <span className="truncate text-[14px] font-semibold tracking-tight">{t("appName")}</span>
          {org && <span className="truncate text-[11px] text-subtle">{org}</span>}
        </span>
      )}
    </Link>
  );
}

/** Sidebar width: wide with labels (default) or a narrow icon rail. Remembered on this device. */
const SIDEBAR_KEY = "nida:sidebar";
const SIDEBAR_EVENT = "nida:sidebar-change";
function useSidebarCollapsed(): [boolean, (v: boolean) => void] {
  const collapsed = React.useSyncExternalStore(
    (cb) => {
      window.addEventListener(SIDEBAR_EVENT, cb);
      window.addEventListener("storage", cb);
      return () => {
        window.removeEventListener(SIDEBAR_EVENT, cb);
        window.removeEventListener("storage", cb);
      };
    },
    () => localStorage.getItem(SIDEBAR_KEY) === "rail",
    () => false,
  );
  const set = React.useCallback((v: boolean) => {
    localStorage.setItem(SIDEBAR_KEY, v ? "rail" : "wide");
    window.dispatchEvent(new Event(SIDEBAR_EVENT));
  }, []);
  return [collapsed, set];
}

/** Desktop sidebar row: icon + section name (wide), or icon with the name as a tooltip (rail). */
function SideItem({ s, active, rail }: { s: NavSection; active: boolean; rail: boolean }) {
  const t = useTranslations("nav");
  return (
    <Link
      href={s.pages[0].href}
      aria-current={active ? "page" : undefined}
      aria-label={rail ? t(`full.${s.key}`) : undefined}
      data-tip={t(`full.${s.key}`)}
      className={cn(
        "group relative flex h-9 items-center gap-2.5 rounded-lg text-[13.5px] transition-colors",
        rail ? "w-9 justify-center" : "w-full px-2.5",
        active ? "bg-surface-solid font-medium text-fg shadow-card ring-1 ring-border" : "text-muted hover:bg-surface-hover hover:text-fg",
      )}
    >
      <s.icon className={cn("size-[18px] shrink-0", active ? "text-accent" : "text-subtle group-hover:text-muted")} aria-hidden />
      {!rail && <span className="truncate">{t(`short.${s.key}`)}</span>}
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
function AccountMenu({ me, placement }: { me: Me; placement: "rail" | "top" | "sidebar" }) {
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
      {placement === "sidebar" ? (
        <button
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-haspopup="menu"
          aria-label={t("shell.account")}
          className="flex w-full items-center gap-2.5 rounded-lg p-1.5 text-start transition hover:bg-surface-hover"
        >
          <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent">
            {name.trim().slice(0, 1).toUpperCase()}
          </span>
          <span className="flex min-w-0 flex-1 flex-col leading-tight">
            <span className="truncate text-[13px] font-medium">{name}</span>
            <span className="truncate text-[11px] text-subtle">{t(`roles.${me.user.role}`)}</span>
          </span>
          <ChevronsUpDown className="size-4 shrink-0 text-subtle" aria-hidden />
        </button>
      ) : (
        <button
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-haspopup="menu"
          aria-label={t("shell.account")}
          data-tip={placement === "rail" ? name : undefined}
          className="flex size-8 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent ring-accent/40 transition hover:ring-2"
        >
          {name.trim().slice(0, 1).toUpperCase()}
        </button>
      )}
      {open && (
        <div
          role="menu"
          className={cn(
            "absolute z-50 flex w-72 flex-col gap-3 rounded-xl border border-border bg-surface-solid p-2.5 shadow-pop animate-pop-in",
            placement === "rail" ? "bottom-0 start-full ms-3" : placement === "sidebar" ? "bottom-full start-0 mb-2" : "end-0 top-full mt-2",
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
            <Link href="/help" role="menuitem" className="flex items-center gap-3 rounded-lg px-2 py-1.5 text-sm text-muted hover:bg-surface-hover hover:text-fg">
              <LifeBuoy className="size-4" aria-hidden /> {t("nav.help")}
            </Link>
            {me.user.is_platform_owner && (
              <Link href="/console" role="menuitem" className="flex items-center gap-3 rounded-lg px-2 py-1.5 text-sm text-muted hover:bg-surface-hover hover:text-fg">
                <ShieldCheck className="size-4" aria-hidden /> {t("nav.owner")}
              </Link>
            )}
            <button
              role="menuitem"
              onClick={logout}
              disabled={busy}
              className="flex items-center gap-3 rounded-lg px-2 py-1.5 text-start text-sm text-muted hover:bg-danger-soft hover:text-danger"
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
    <nav aria-label={t(`full.${section.key}`)} className="-mx-4 mb-6 overflow-x-auto px-4 sm:mx-0 sm:px-0">
      <div className="flex min-w-max gap-1 border-b border-border">
        {section.pages.map((p) => {
          const active = pageActive(pathname, p);
          return (
            <Link
              key={p.key}
              href={p.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "relative -mb-px flex items-center gap-2 whitespace-nowrap border-b-2 px-2.5 pb-2.5 pt-1.5 text-[13.5px] transition-colors",
                active ? "border-accent font-medium text-fg" : "border-transparent text-muted hover:border-border-strong hover:text-fg",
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

/** Desktop sidebar (lg and up): logo + company, search, the sections, then bell, help and account. */
function DesktopSidebar({ me, main, activeKey }: { me: Me; main: NavSection[]; activeKey?: string }) {
  const t = useTranslations();
  const [rail, setRail] = useSidebarCollapsed();
  const Toggle = rail ? PanelLeftOpen : PanelLeftClose;
  // The coloured column runs the full height of the page; the sidebar inside it stays put while the page scrolls.
  return (
    <div className={cn("relative z-30 hidden shrink-0 border-e border-border bg-sidebar lg:block", rail ? "w-[60px]" : "w-[236px]")}>
      <aside
        className={cn(
          "sticky top-0 flex h-dvh flex-col py-3",
          rail ? "items-center px-2" : "px-3",
        )}
      >
        <div className={cn("flex items-center gap-2", rail ? "flex-col" : "justify-between px-1")}>
          <Logo withName={!rail} org={me.org.name} />
          <button
            type="button"
            onClick={() => setRail(!rail)}
            aria-label={rail ? t("shell.expand") : t("shell.collapse")}
            data-tip={rail ? t("shell.expand") : t("shell.collapse")}
            className="flex size-7 shrink-0 items-center justify-center rounded-md text-subtle transition hover:bg-surface-hover hover:text-fg"
          >
            <Toggle className="size-4 rtl:-scale-x-100" aria-hidden />
          </button>
        </div>
        <div className={cn("mt-4", rail && "flex justify-center")}>
          <SearchButton placement={rail ? "rail" : "sidebar"} />
        </div>
        <nav aria-label={t("nav.label")} className={cn("mt-4 flex flex-1 flex-col gap-0.5 overflow-y-auto", rail && "items-center")}>
          {main.map((s) => (
            <SideItem key={s.key} s={s} active={activeKey === s.key} rail={rail} />
          ))}
        </nav>
        <div className={cn("flex flex-col gap-1 border-t border-border pt-3", rail && "items-center")}>
          <div className={cn("flex items-center gap-1", rail ? "flex-col" : "px-1")}>
            <NotificationBell className="p-2" />
            <Link
              href="/help"
              aria-label={t("nav.help")}
              data-tip={t("nav.help")}
              className="rounded-lg p-2 text-muted transition hover:bg-surface-hover hover:text-fg"
            >
              <LifeBuoy className="size-4" aria-hidden />
            </Link>
          </div>
          <AccountMenu me={me} placement={rail ? "rail" : "sidebar"} />
        </div>
      </aside>
    </div>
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
      <DesktopSidebar me={me} main={main} activeKey={section?.key} />

      {/* Phone top bar */}
      <header className="material sticky top-0 z-40 flex items-center justify-between border-x-0 border-t-0 px-4 py-2 pt-[max(0.5rem,env(safe-area-inset-top))] lg:hidden">
        <Logo withName />
        <div className="flex items-center gap-1">
          <SearchButton placement="top" />
          <NotificationBell />
          {setup && (
            <Link
              href={setup.pages[0].href}
              aria-label={t("full.setup")}
              aria-current={section?.key === "setup" ? "page" : undefined}
              className={cn("rounded-lg p-2 transition hover:bg-surface-hover", section?.key === "setup" ? "text-accent" : "text-muted")}
            >
              <Settings className="size-5" />
            </Link>
          )}
          <AccountMenu me={me} placement="top" />
        </div>
      </header>

      <main className="mx-auto w-full min-w-0 max-w-[1200px] flex-1 px-4 pb-[calc(5.5rem+env(safe-area-inset-bottom))] pt-4 sm:px-6 lg:px-10 lg:pb-10 lg:pt-7">
        <AccountBanners me={me} />
        {section && <SectionTabs section={section} />}
        <TitleShownByTabs.Provider value={titleInTabs}>{children}</TitleShownByTabs.Provider>
      </main>

      <PaletteHost me={me} />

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
                className={cn("relative flex flex-col items-center gap-0.5 pb-1.5 pt-2 text-[11px]", active ? "font-semibold text-accent" : "text-muted")}
              >
                {active && <span aria-hidden className="absolute inset-x-5 top-0 h-0.5 rounded-full bg-accent" />}
                <s.icon className="size-[22px]" aria-hidden />
                <span className="max-w-full truncate px-0.5">{t(`short.${s.key}`)}</span>
              </Link>
            );
          })}
      </nav>
    </div>
  );
}
