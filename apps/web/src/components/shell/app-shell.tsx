"use client";
import { LogOut, Menu, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Link, usePathname } from "@/i18n/navigation";
import { api, type Me } from "@/lib/api";
import { cn } from "@/lib/utils";
import { navFor } from "./nav";
import { AccountBanners } from "./banners";
import { LocaleSwitch, ThemeSwitch } from "./preferences";
import { NotificationBell } from "./notifications";

function Brand() {
  const t = useTranslations("common");
  return (
    <Link href="/" className="flex items-center gap-2.5 px-2">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/icon.svg" alt="" className="size-8 rounded-[10px] shadow-sm" />
      <span className="text-[15px] font-semibold tracking-tight">{t("appName")}</span>
    </Link>
  );
}

function NavList({ me, onNavigate }: { me: Me; onNavigate?: () => void }) {
  const t = useTranslations("nav");
  const pathname = usePathname();
  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));
  return (
    <nav className="flex flex-col gap-5" aria-label={t("label")}>
      {navFor(me).map((group) => (
        <div key={group.key} className="flex flex-col gap-0.5">
          <p className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-subtle">
            {t(`groups.${group.key}`)}
          </p>
          {group.items.map((item) => {
            const active = isActive(item.href);
            return (
              <Link
                key={item.key}
                href={item.href}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "group relative flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition-colors",
                  active ? "bg-accent-soft font-medium text-accent" : "text-muted hover:bg-surface-muted hover:text-fg",
                )}
              >
                {active && <span className="absolute inset-y-2 start-0 w-[3px] rounded-full bg-accent" />}
                <item.icon className="size-[18px] shrink-0" />
                <span className="flex-1 truncate">{t(item.key)}</span>
              </Link>
            );
          })}
        </div>
      ))}
    </nav>
  );
}

function Account({ me }: { me: Me }) {
  const t = useTranslations();
  const [busy, setBusy] = React.useState(false);
  const logout = async () => {
    setBusy(true);
    await api("/auth/logout", { method: "POST" }).catch(() => null);
    window.location.replace(window.location.pathname.split("/").slice(0, 2).join("/") + "/login");
  };
  const initials = (me.user.full_name || me.user.email).trim().slice(0, 1).toUpperCase();
  return (
    <div className="flex flex-col gap-3 border-t border-border pt-4">
      <div className="flex items-center gap-2">
        <ThemeSwitch className="flex-1" />
        <LocaleSwitch className="px-2" />
      </div>
      <div className="flex items-center gap-3 rounded-xl px-2 py-1">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent">
          {initials}
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">{me.user.full_name || me.user.email}</p>
          <p className="truncate text-xs text-subtle">
            {me.org.name} · {t(`roles.${me.user.role}`)}
          </p>
        </div>
        <NotificationBell />
        <button
          onClick={logout}
          disabled={busy}
          aria-label={t("shell.logout")}
          title={t("shell.logout")}
          className="rounded-lg p-2 text-muted transition hover:bg-surface-muted hover:text-danger"
        >
          <LogOut className="size-4 rtl:-scale-x-100" />
        </button>
      </div>
    </div>
  );
}

export function AppShell({ me, children }: { me: Me; children: React.ReactNode }) {
  const t = useTranslations("shell");
  const [open, setOpen] = React.useState(false);
  const pathname = usePathname();
  // eslint-disable-next-line react-hooks/set-state-in-effect -- close the drawer after navigation
  React.useEffect(() => setOpen(false), [pathname]);

  // The onboarding wizard is a focused, full-screen flow without the sidebar.
  if (pathname.startsWith("/onboarding")) return <>{children}</>;

  return (
    <div className="min-h-dvh lg:flex">
      {/* Desktop sidebar */}
      <aside className="material sticky top-0 hidden h-dvh w-[264px] shrink-0 flex-col gap-6 border-y-0 border-s-0 p-4 lg:flex">
        <Brand />
        <div className="-mx-1 flex-1 overflow-y-auto px-1">
          <NavList me={me} />
        </div>
        <Account me={me} />
      </aside>

      {/* Mobile top bar */}
      <header className="material sticky top-0 z-40 flex items-center justify-between border-x-0 border-t-0 px-4 py-3 pt-[max(0.75rem,env(safe-area-inset-top))] lg:hidden">
        <Brand />
        <div className="flex items-center gap-1">
          <NotificationBell />
          <button
            onClick={() => setOpen(true)}
          aria-label={t("menu")}
          className="rounded-xl p-2 text-muted transition hover:bg-surface-muted"
        >
          <Menu className="size-5" />
          </button>
        </div>
      </header>

      {/* Mobile drawer */}
      {open && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label={t("menu")}>
          <div className="absolute inset-0 bg-black/30 backdrop-blur-[2px] animate-fade-in" onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 start-0 flex w-[86%] max-w-[320px] flex-col gap-6 bg-surface-solid p-4 shadow-2xl animate-slide-up">
            <div className="flex items-center justify-between">
              <Brand />
              <button onClick={() => setOpen(false)} aria-label={t("close")} className="rounded-xl p-2 text-muted">
                <X className="size-5" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto">
              <NavList me={me} onNavigate={() => setOpen(false)} />
            </div>
            <Account me={me} />
          </div>
        </div>
      )}

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 pb-[max(1.5rem,env(safe-area-inset-bottom))] sm:px-6 lg:px-10 lg:py-10">
        <AccountBanners me={me} />
        {children}
      </main>
    </div>
  );
}
