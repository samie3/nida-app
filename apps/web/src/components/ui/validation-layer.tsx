"use client";
import { AlertCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { validityKey } from "@/lib/validity";

type Field = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

/**
 * Replaces the browser's own "Please fill out this field" bubble (always in the browser's language) with
 * our own message in the app's language, under the first invalid field. Works for every form that uses
 * plain `required` / `type=email` / `minLength` / `pattern`…, with no per-form code.
 */
export function ValidationLayer() {
  const t = useTranslations("validation");
  const [msg, setMsg] = React.useState<{ text: string; el: Field; x: number; y: number; w: number } | null>(null);
  const tRef = React.useRef(t);
  React.useEffect(() => {
    tRef.current = t;
  }, [t]);

  React.useEffect(() => {
    let batch: Field[] = [];
    let shown: Field | null = null;
    const place = (el: Field, text: string) => {
      const r = el.getBoundingClientRect();
      setMsg({ text, el, x: document.dir === "rtl" ? r.right : r.left, y: r.bottom + 6, w: r.width });
    };
    const textFor = (el: Field) => {
      if (el.validity.customError && el.validationMessage) return el.validationMessage;
      const { key, arg } = validityKey(el);
      const custom = el.getAttribute("data-msg");
      if (custom && (key === "pattern" || key === "format")) return custom;
      const n = arg ? Number(el.getAttribute(arg === "minLength" ? "minlength" : arg === "maxLength" ? "maxlength" : arg)) : undefined;
      return tRef.current(key, { n: n ?? "" });
    };
    const onInvalid = (e: Event) => {
      const el = e.target as Field;
      if (!el || !("validity" in el)) return;
      e.preventDefault();
      el.setAttribute("aria-invalid", "true");
      batch.push(el);
      if (batch.length === 1)
        queueMicrotask(() => {
          const first = batch.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))[0];
          batch = [];
          shown = first;
          first.focus({ preventScroll: false });
          if (first.getBoundingClientRect().top < 0 || first.getBoundingClientRect().bottom > window.innerHeight)
            first.scrollIntoView({ block: "center" });
          requestAnimationFrame(() => place(first, textFor(first)));
        });
    };
    const onEdit = (e: Event) => {
      const el = e.target as Field;
      if (!el || !("validity" in el)) return;
      // A required field holding only spaces counts as empty (the API trims it and would refuse it).
      if (el.required && el.tagName !== "SELECT" && "setCustomValidity" in el && !["checkbox", "radio", "file"].includes(el.type))
        el.setCustomValidity(el.value !== "" && el.value.trim() === "" ? tRef.current("required") : "");
      if (el.getAttribute("aria-invalid") !== "true") return;
      if (el.validity.valid) el.removeAttribute("aria-invalid");
      if (el === shown) {
        shown = null;
        setMsg(null);
      }
    };
    const onMove = () => {
      if (shown && document.contains(shown)) place(shown, textFor(shown));
      else if (shown) {
        shown = null;
        setMsg(null);
      }
    };
    document.addEventListener("invalid", onInvalid, true);
    document.addEventListener("input", onEdit, true);
    document.addEventListener("change", onEdit, true);
    window.addEventListener("scroll", onMove, true);
    window.addEventListener("resize", onMove);
    return () => {
      document.removeEventListener("invalid", onInvalid, true);
      document.removeEventListener("input", onEdit, true);
      document.removeEventListener("change", onEdit, true);
      window.removeEventListener("scroll", onMove, true);
      window.removeEventListener("resize", onMove);
    };
  }, []);

  if (!msg) return null;
  const rtl = typeof document !== "undefined" && document.dir === "rtl";
  return (
    <div
      role="alert"
      className="pointer-events-none fixed z-[70] flex items-center gap-1.5 rounded-lg bg-danger px-2.5 py-1.5 text-xs font-medium text-white shadow-card animate-fade-in"
      style={{ top: msg.y, maxWidth: Math.max(msg.w, 220), ...(rtl ? { right: window.innerWidth - msg.x } : { left: msg.x }) }}
    >
      <AlertCircle className="size-3.5 shrink-0" aria-hidden />
      {msg.text}
    </div>
  );
}
