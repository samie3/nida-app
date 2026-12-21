"use client";
import * as React from "react";

/**
 * One tooltip for the whole app. Any element with `data-tip="…"` shows a small label on mouse hover or
 * keyboard focus (icon buttons get it automatically from their aria-label, see Button). The bubble is drawn
 * in a fixed layer, so tables and scroll areas never clip it.
 */
export function TooltipLayer() {
  const [tip, setTip] = React.useState<{ text: string; x: number; y: number; below: boolean } | null>(null);
  const current = React.useRef<Element | null>(null);

  React.useEffect(() => {
    const show = (el: Element) => {
      const text = el.getAttribute("data-tip");
      if (!text) return;
      current.current = el;
      const r = el.getBoundingClientRect();
      const below = r.top < 48;
      setTip({ text, x: r.left + r.width / 2, y: below ? r.bottom + 6 : r.top - 6, below });
    };
    const hide = () => {
      current.current = null;
      setTip(null);
    };
    const over = (e: PointerEvent) => {
      if (e.pointerType === "touch") return;
      const el = (e.target as Element | null)?.closest?.("[data-tip]");
      if (el && el !== current.current) show(el);
      else if (!el && current.current) hide();
    };
    const focus = (e: FocusEvent) => {
      const el = (e.target as Element | null)?.closest?.("[data-tip]");
      if (el && (el as HTMLElement).matches(":focus-visible")) show(el);
    };
    document.addEventListener("pointerover", over);
    document.addEventListener("focusin", focus);
    document.addEventListener("focusout", hide);
    document.addEventListener("pointerdown", hide);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      document.removeEventListener("pointerover", over);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("pointerdown", hide);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, []);

  if (!tip) return null;
  return (
    <div
      role="tooltip"
      className="pointer-events-none fixed z-[70] max-w-64 rounded-lg bg-fg px-2 py-1 text-xs font-medium text-bg shadow-card animate-fade-in"
      style={{
        left: Math.min(Math.max(tip.x, 72), (typeof window === "undefined" ? 1e4 : window.innerWidth) - 72),
        top: tip.y,
        transform: `translate(-50%, ${tip.below ? "0" : "-100%"})`,
      }}
    >
      {tip.text}
    </div>
  );
}
