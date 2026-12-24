"use client";
import { AlertCircle, ArrowRight, CheckCircle2, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Link } from "@/i18n/navigation";
import { fixForMessage, type ErrorFix } from "@/lib/errors";

type Toast = { id: number; message: string; tone: "success" | "error"; fix?: ErrorFix };
const Ctx = React.createContext<(message: string, tone?: Toast["tone"]) => void>(() => {});

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const t = useTranslations("common");
  const [toasts, setToasts] = React.useState<Toast[]>([]);
  const dismiss = React.useCallback((id: number) => setToasts((all) => all.filter((x) => x.id !== id)), []);
  const push = React.useCallback((message: string, tone: Toast["tone"] = "success") => {
    const id = Date.now() + Math.random();
    // Errors that have a known fix (see ERROR_FIXES) get a button straight to it, and stay longer.
    const fix = tone === "error" ? fixForMessage(message) : undefined;
    // At most 3 on screen; the same message twice in a row is shown once.
    setToasts((all) => [...all.filter((x) => x.message !== message), { id, message, tone, fix }].slice(-3));
    setTimeout(() => setToasts((all) => all.filter((x) => x.id !== id)), fix ? 8000 : tone === "error" ? 5000 : 3500);
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      {/* Bottom centre on phones (above the tab bar), bottom end corner on desktop. */}
      <div className="pointer-events-none fixed inset-x-0 bottom-20 z-[60] flex flex-col items-center gap-2 px-4 lg:bottom-5 lg:items-end lg:px-5">
        {toasts.map((x) => (
          <div
            key={x.id}
            role={x.tone === "error" ? "alert" : "status"}
            className="pointer-events-auto flex w-full max-w-sm items-start gap-2.5 rounded-xl border border-border bg-surface-solid py-3 pe-2 ps-3.5 text-sm text-fg shadow-pop animate-pop-in"
          >
            {x.tone === "error" ? (
              <AlertCircle className="mt-px size-[18px] shrink-0 text-danger" aria-hidden />
            ) : (
              <CheckCircle2 className="mt-px size-[18px] shrink-0 text-success" aria-hidden />
            )}
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <p className="leading-5">{x.message}</p>
              {x.fix && (
                <Link
                  href={x.fix.href}
                  onClick={() => dismiss(x.id)}
                  className="inline-flex w-fit items-center gap-1 rounded-md bg-danger px-2.5 py-1 text-xs font-medium text-white hover:opacity-90"
                >
                  {x.fix.label} <ArrowRight className="size-3 rtl:rotate-180" aria-hidden />
                </Link>
              )}
            </div>
            <button
              type="button"
              onClick={() => dismiss(x.id)}
              aria-label={t("close")}
              className="shrink-0 rounded-md p-1 text-subtle transition hover:bg-surface-hover hover:text-fg"
            >
              <X className="size-3.5" aria-hidden />
            </button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export const useToast = () => React.useContext(Ctx);
