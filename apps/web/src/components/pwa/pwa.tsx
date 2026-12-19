"use client";
import { Download, Share, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Button } from "@/components/ui/button";

/** Registers /sw.js (production builds only, so `next dev` hot reload is never affected). */
export function ServiceWorkerRegister() {
  React.useEffect(() => {
    if (process.env.NODE_ENV !== "production" || !("serviceWorker" in navigator)) return;
    const register = () => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => undefined);
    if (document.readyState === "complete") register();
    else window.addEventListener("load", register, { once: true });
  }, []);
  return null;
}

type InstallEvent = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> };
const DISMISS_KEY = "nida:install-dismissed";
const DISMISS_DAYS = 30;

function dismissedRecently(): boolean {
  try {
    const at = Number(localStorage.getItem(DISMISS_KEY) || 0);
    return Date.now() - at < DISMISS_DAYS * 86_400_000;
  } catch {
    return false;
  }
}

function isStandalone(): boolean {
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  );
}

/** "Install the app" card: Chrome/Edge/Android use the real prompt; iPhone/iPad get the Share hint. */
export function InstallPrompt() {
  const t = useTranslations("pwa");
  const [event, setEvent] = React.useState<InstallEvent | null>(null);
  const [ios, setIos] = React.useState(false);
  const [open, setOpen] = React.useState(false);

  React.useEffect(() => {
    if (isStandalone() || dismissedRecently()) return;
    const onPrompt = (e: Event) => {
      e.preventDefault();
      setEvent(e as InstallEvent);
      setOpen(true);
    };
    window.addEventListener("beforeinstallprompt", onPrompt);
    const ua = navigator.userAgent;
    const iosSafari = /iPhone|iPad|iPod/.test(ua) && /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS/.test(ua);
    let timer: ReturnType<typeof setTimeout> | undefined;
    if (iosSafari) timer = setTimeout(() => (setIos(true), setOpen(true)), 4000);
    const onInstalled = () => setOpen(false);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
      if (timer) clearTimeout(timer);
    };
  }, []);

  const dismiss = () => {
    try {
      localStorage.setItem(DISMISS_KEY, String(Date.now()));
    } catch {
      /* private mode */
    }
    setOpen(false);
  };

  if (!open) return null;
  return (
    <div
      role="dialog"
      aria-label={t("title")}
      className="material fixed inset-x-3 bottom-3 z-40 flex items-start gap-3 rounded-3xl p-4 shadow-2xl animate-slide-up sm:inset-x-auto sm:end-6 sm:bottom-6 sm:w-[380px]"
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/icons/icon-192.png" alt="" className="size-11 shrink-0 rounded-xl" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p className="text-sm font-semibold">{t("title")}</p>
        <p className="text-xs text-muted">
          {ios ? (
            <>
              {t("iosHintBefore")} <Share className="inline size-3.5 align-[-2px]" aria-label={t("share")} /> {t("iosHintAfter")}
            </>
          ) : (
            t("body")
          )}
        </p>
        {event && (
          <div className="mt-2 flex gap-2">
            <Button
              size="sm"
              onClick={async () => {
                await event.prompt();
                await event.userChoice.catch(() => undefined);
                setEvent(null);
                setOpen(false);
              }}
            >
              <Download /> {t("install")}
            </Button>
            <Button size="sm" variant="ghost" onClick={dismiss}>
              {t("later")}
            </Button>
          </div>
        )}
      </div>
      <button onClick={dismiss} aria-label={t("close")} className="rounded-full p-1 text-muted transition hover:bg-surface-muted hover:text-fg">
        <X className="size-4" />
      </button>
    </div>
  );
}
