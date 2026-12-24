"use client";
import { X } from "lucide-react";
import * as React from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/utils";

const noop = () => () => {};
const isClient = () => true;
const isServer = () => false;
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Side panel (end edge on desktop, bottom sheet on phones). A real modal dialog: Esc or the backdrop
 * closes it, Tab stays inside it, the first field gets focus (unless one has autoFocus) and focus goes
 * back to the button that opened it when it closes.
 */
export function Sheet({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  closeLabel,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  closeLabel: string;
}) {
  const panel = React.useRef<HTMLDivElement>(null);
  const titleId = React.useId();
  const descId = React.useId();
  // Callers often pass an inline arrow; keep the latest one without re-running the open/close effect.
  const close = React.useRef(onClose);
  React.useEffect(() => {
    close.current = onClose;
  });

  React.useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close.current();
        return;
      }
      if (e.key !== "Tab" || !panel.current) return;
      const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null);
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    // Focus after the portal paints: an autoFocus field wins, else the first field, else the panel.
    const id = window.setTimeout(() => {
      const root = panel.current;
      if (!root || root.contains(document.activeElement)) return;
      // On touch phones focus the panel only, so the keyboard does not pop up over the form.
      const fine = window.matchMedia("(pointer: fine)").matches;
      const body = root.querySelector<HTMLElement>("[data-sheet-body]");
      const target = (fine && body?.querySelector<HTMLElement>("input:not([type=hidden]), select, textarea")) || root;
      target.focus({ preventScroll: true });
    }, 30);
    return () => {
      window.clearTimeout(id);
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevOverflow;
      if (opener && document.contains(opener)) opener.focus({ preventScroll: true });
    };
  }, [open]);

  // Rendered into <body> so a transformed/animated ancestor (cards slide in) can't trap the fixed panel.
  const mounted = React.useSyncExternalStore(noop, isClient, isServer);
  if (!open || !mounted) return null;
  return createPortal(
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={description ? descId : undefined}>
      <div className="absolute inset-0 bg-[var(--overlay)] animate-fade-in" onClick={() => close.current()} />
      <div
        ref={panel}
        tabIndex={-1}
        className={cn(
          "absolute inset-x-0 bottom-0 flex max-h-[92dvh] flex-col rounded-t-2xl border border-border bg-surface-solid shadow-pop outline-none animate-slide-up",
          "sm:inset-y-2 sm:end-2 sm:start-auto sm:max-h-none sm:w-[480px] sm:rounded-2xl",
        )}
      >
        {/* Grab handle: tells phone users this is a sheet. */}
        <div aria-hidden className="mx-auto mt-2 h-1 w-10 rounded-full bg-border-strong sm:hidden" />
        <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
          <div className="flex min-w-0 flex-col gap-1">
            <h2 id={titleId} className="text-base font-semibold leading-6">
              {title}
            </h2>
            {description && (
              <p id={descId} className="text-[13px] leading-relaxed text-muted">
                {description}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={() => close.current()}
            aria-label={closeLabel}
            className="-me-1.5 -mt-0.5 rounded-lg p-1.5 text-muted transition hover:bg-surface-hover hover:text-fg"
          >
            <X className="size-[18px]" />
          </button>
        </div>
        <div data-sheet-body className="flex-1 overflow-y-auto overscroll-contain p-5">
          {children}
        </div>
        {footer && (
          <div className="flex justify-end gap-2 border-t border-border bg-bg/40 px-5 py-3.5 pb-[max(0.875rem,env(safe-area-inset-bottom))] sm:rounded-b-2xl sm:pb-3.5">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
