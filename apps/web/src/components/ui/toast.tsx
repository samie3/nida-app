"use client";
import { AlertCircle, ArrowRight, CheckCircle2 } from "lucide-react";
import * as React from "react";
import { Link } from "@/i18n/navigation";
import { fixForMessage, type ErrorFix } from "@/lib/errors";
import { cn } from "@/lib/utils";

type Toast = { id: number; message: string; tone: "success" | "error"; fix?: ErrorFix };
const Ctx = React.createContext<(message: string, tone?: Toast["tone"]) => void>(() => {});

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = React.useState<Toast[]>([]);
  const push = React.useCallback((message: string, tone: Toast["tone"] = "success") => {
    const id = Date.now() + Math.random();
    // Errors that have a known fix (see ERROR_FIXES) get a button straight to it, and stay longer.
    const fix = tone === "error" ? fixForMessage(message) : undefined;
    setToasts((t) => [...t, { id, message, tone, fix }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), fix ? 8000 : 3500);
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-20 z-[60] flex flex-col items-center gap-2 px-4 lg:bottom-6" aria-live="polite">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={cn(
              "material pointer-events-auto flex items-center gap-2 rounded-2xl px-4 py-3 text-sm shadow-card animate-slide-up",
              t.tone === "error" ? "text-danger" : "text-fg",
            )}
          >
            {t.tone === "error" ? <AlertCircle className="size-4" /> : <CheckCircle2 className="size-4 text-success" />}
            {t.message}
            {t.fix && (
              <Link
                href={t.fix.href}
                onClick={() => setToasts((all) => all.filter((x) => x.id !== t.id))}
                className="ms-1 inline-flex shrink-0 items-center gap-1 rounded-lg bg-danger px-2.5 py-1 text-xs font-medium text-white hover:opacity-90"
              >
                {t.fix.label} <ArrowRight className="size-3 rtl:rotate-180" aria-hidden />
              </Link>
            )}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export const useToast = () => React.useContext(Ctx);
