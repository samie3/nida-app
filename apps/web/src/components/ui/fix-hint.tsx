"use client";
import { AlertTriangle, ArrowRight, CircleAlert, Info, type LucideIcon } from "lucide-react";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { cn } from "@/lib/utils";

type Tone = "info" | "warning" | "danger";

const TONES: Record<Tone, { box: string; icon: LucideIcon; btn: string }> = {
  info: { box: "bg-accent-soft text-fg", icon: Info, btn: "bg-accent text-accent-fg hover:bg-accent-hover" },
  warning: { box: "bg-warning-soft text-fg", icon: AlertTriangle, btn: "bg-warning text-white hover:opacity-90" },
  danger: { box: "bg-danger-soft text-fg", icon: CircleAlert, btn: "bg-danger text-white hover:opacity-90" },
};
const ICON_COLOR: Record<Tone, string> = { info: "text-accent", warning: "text-warning", danger: "text-danger" };

/**
 * A warning / error / empty-state hint that takes you to the fix: a deep link (href, e.g.
 * "/phones?open=add") or an inline action (onAction). Use it for every message that has a fix.
 */
export function FixHint({
  children,
  tone = "warning",
  icon,
  href,
  onAction,
  action,
  actionIcon: ActionIcon,
  className,
  compact,
}: {
  children: React.ReactNode;
  tone?: Tone;
  icon?: LucideIcon;
  /** Where the fix is (internal path; may carry ?tab= / ?open= / #anchor). */
  href?: string;
  onAction?: () => void;
  /** Button text; keep it a short verb ("Add SIM"). */
  action?: string;
  actionIcon?: LucideIcon;
  className?: string;
  /** Smaller, inline variant for use inside cards and forms. */
  compact?: boolean;
}) {
  const t = TONES[tone];
  const Icon = icon ?? t.icon;
  const btnClass = cn(
    "inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 font-medium transition-all active:scale-[0.98] [&_svg]:size-3.5",
    compact ? "h-7 text-xs" : "h-8 text-sm",
    t.btn,
  );
  const inner = (
    <>
      {ActionIcon ? <ActionIcon aria-hidden /> : null}
      {action}
      {!ActionIcon && <ArrowRight aria-hidden className="rtl:rotate-180" />}
    </>
  );
  return (
    <div
      role={tone === "info" ? "status" : "alert"}
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 rounded-2xl",
        compact ? "px-3 py-2 text-xs" : "p-3.5 text-sm",
        t.box,
        className,
      )}
    >
      <Icon className={cn("shrink-0", compact ? "size-3.5" : "size-4", ICON_COLOR[tone])} aria-hidden />
      <div className="min-w-0 flex-1 basis-48">{children}</div>
      {action && href && (
        <Link href={href} className={btnClass}>
          {inner}
        </Link>
      )}
      {action && !href && onAction && (
        <button type="button" onClick={onAction} className={btnClass}>
          {inner}
        </button>
      )}
    </div>
  );
}

/**
 * Deep links that open a dialog: "/phones?open=add" calls onOpen("add") once and then removes the
 * parameter, so reloading or going back does not open it again. Keeps other parameters (e.g. ?tab=).
 */
export function useOpenParam(onOpen: (what: string) => void) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const what = params.get("open");
  const cb = React.useRef(onOpen);
  React.useEffect(() => {
    cb.current = onOpen;
  });
  React.useEffect(() => {
    if (!what) return;
    cb.current(what);
    const rest = new URLSearchParams(params.toString());
    rest.delete("open");
    const qs = rest.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }, [what, params, pathname, router]);
}

/** Scroll to and briefly highlight `#id` after the page renders (for deep links to a section). */
export function useHashFocus(ready: boolean) {
  React.useEffect(() => {
    if (!ready || typeof window === "undefined" || !window.location.hash) return;
    const el = document.getElementById(decodeURIComponent(window.location.hash.slice(1)));
    if (!el) return;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.add("ring-2", "ring-accent", "ring-offset-2", "ring-offset-bg");
    const t = window.setTimeout(() => el.classList.remove("ring-2", "ring-accent", "ring-offset-2", "ring-offset-bg"), 2200);
    return () => window.clearTimeout(t);
  }, [ready]);
}
