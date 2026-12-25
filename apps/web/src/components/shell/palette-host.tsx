"use client";
import { Search } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { usePathname, useRouter } from "@/i18n/navigation";
import type { Me } from "@/lib/api";
import { isTypingTarget } from "@/lib/command-search";
import { cn } from "@/lib/utils";

/**
 * The always-on part of ⌘K search: the keyboard shortcuts and the search buttons. The palette itself
 * (command-palette.tsx: page list, actions, lead search) is a separate file the browser downloads when the
 * page is idle or on the first ⌘K, so it is not part of the first page load.
 */

/** Ask the palette to open (the search buttons in the rail and top bar). */
export const OPEN_PALETTE = "nida:command-palette";
export function openPalette() {
  window.dispatchEvent(new Event(OPEN_PALETTE));
}

// "G then a letter" jumps to a page, like Linear / GitHub.
const GO_KEYS: Record<string, string> = { h: "/", l: "/leads", d: "/deals", c: "/calls", m: "/campaigns", i: "/inbox", a: "/agent-studio", s: "/settings" };

const noop = () => () => {};
const loadPalette = () => import("./command-palette");
const CommandPalette = React.lazy(() => loadPalette().then((m) => ({ default: m.CommandPalette })));

export function PaletteHost({ me }: { me: Me }) {
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = React.useState(false);
  const returnFocus = React.useRef<HTMLElement | null>(null);

  const show = React.useCallback(() => {
    returnFocus.current = document.activeElement as HTMLElement | null;
    setOpen(true);
  }, []);
  const close = React.useCallback(() => {
    setOpen(false);
    returnFocus.current?.focus?.();
  }, []);
  const picked = React.useCallback(() => setOpen(false), []);

  // Fetch the palette code once the page is idle, so the first ⌘K opens at once.
  React.useEffect(() => {
    const w = window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number; cancelIdleCallback?: (id: number) => void };
    if (w.requestIdleCallback) {
      const id = w.requestIdleCallback(() => void loadPalette(), { timeout: 4000 });
      return () => w.cancelIdleCallback?.(id);
    }
    const id = setTimeout(() => void loadPalette(), 2500);
    return () => clearTimeout(id);
  }, []);

  // Global shortcuts.
  React.useEffect(() => {
    let goAt = 0;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (open) close();
        else show();
        return;
      }
      if (open || e.metaKey || e.ctrlKey || e.altKey || isTypingTarget(e.target)) return;
      if (e.key === "/") {
        e.preventDefault();
        show();
      } else if (e.key.toLowerCase() === "g") {
        goAt = Date.now();
      } else if (goAt && Date.now() - goAt < 1200 && GO_KEYS[e.key.toLowerCase()]) {
        goAt = 0;
        router.push(GO_KEYS[e.key.toLowerCase()]);
      } else {
        goAt = 0;
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_PALETTE, show);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_PALETTE, show);
    };
  }, [open, show, close, router]);

  // Close after navigating.
  // eslint-disable-next-line react-hooks/set-state-in-effect -- close after navigation
  React.useEffect(() => setOpen(false), [pathname]);

  if (!open) return null;
  return (
    <React.Suspense fallback={null}>
      <CommandPalette me={me} onClose={close} onPicked={picked} />
    </React.Suspense>
  );
}

/** The search button for the rail / top bar. Shows the right shortcut for the device. */
export function SearchButton({ placement }: { placement: "rail" | "top" | "sidebar" }) {
  const t = useTranslations("palette");
  const mac = React.useSyncExternalStore(
    noop,
    () => /Mac|iPhone|iPad/.test(navigator.platform),
    () => false,
  );
  const label = `${t("title")} (${mac ? "⌘" : "Ctrl+"}K)`;
  // Wide sidebar: looks like a search field with the shortcut on the end (Linear / Vercel).
  if (placement === "sidebar")
    return (
      <button
        type="button"
        onClick={openPalette}
        aria-label={label}
        aria-keyshortcuts="Meta+K Control+K"
        className="flex h-9 w-full items-center gap-2 rounded-lg border border-border bg-surface-solid px-2.5 text-[13px] text-subtle shadow-card transition hover:border-border-strong hover:text-muted"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        <span className="flex-1 truncate text-start">{t("title")}…</span>
        <span className="kbd" aria-hidden>
          {mac ? "⌘K" : "Ctrl K"}
        </span>
      </button>
    );
  return (
    <button
      type="button"
      onClick={openPalette}
      aria-label={t("title")}
      aria-keyshortcuts="Meta+K Control+K"
      data-tip={placement === "rail" ? label : t("title")}
      className={cn(
        "flex items-center justify-center text-muted transition hover:bg-surface-hover hover:text-fg",
        placement === "rail" ? "size-9 rounded-lg" : "rounded-lg p-2",
      )}
    >
      <Search className={placement === "rail" ? "size-[18px]" : "size-5"} aria-hidden />
    </button>
  );
}
