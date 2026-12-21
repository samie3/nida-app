"use client";
import { CheckCircle2, Loader2, QrCode, RefreshCw, Smartphone, Unlink, WifiOff } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmButton } from "@/components/ui/confirm";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone } from "@/lib/format";
import { nextQrState, QR_GIVE_UP_MS, QR_OFFLINE_RETRY_MS, QR_POLL_MS, type QrState } from "@/lib/whatsapp-qr";

/** WhatsApp linked by QR, like WhatsApp Web: show a code, scan it from the phone, done. */
export function WhatsAppQrLink({ canAdmin, onLinked }: { canAdmin: boolean; onLinked?: () => void }) {
  const t = useTranslations("waQr");
  const toast = useToast();
  const errorText = useErrorText();
  const [st, setSt] = React.useState<QrState | null>(null);
  const [failed, setFailed] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [expired, setExpired] = React.useState(false);
  const [retrying, setRetrying] = React.useState(false);
  const since = React.useRef<number>(0);
  const linkedCb = React.useRef(onLinked);
  React.useEffect(() => {
    linkedCb.current = onLinked;
  });

  const load = React.useCallback(async () => {
    try {
      const next = await api<QrState>("/messaging/whatsapp-qr");
      setSt((prev) => {
        if (prev && prev.status !== "connected" && next.status === "connected") linkedCb.current?.();
        return nextQrState(prev, next);
      });
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  React.useEffect(() => {
    void load();
  }, [load]);

  // While a code is on screen (or the phone is linking), refresh every ~2 s; stop after a few minutes.
  const polling = !!st && (st.status === "qr" || st.status === "connecting") && !expired;
  React.useEffect(() => {
    if (!polling) return;
    const id = window.setInterval(() => {
      if (Date.now() - since.current > QR_GIVE_UP_MS) {
        setExpired(true);
        return;
      }
      void load();
    }, QR_POLL_MS);
    return () => window.clearInterval(id);
  }, [polling, load]);

  // Bridge not answering: look again every few seconds, so the panel recovers by itself.
  const offline = failed || st?.status === "unreachable";
  React.useEffect(() => {
    if (!offline) return;
    const id = window.setInterval(() => void load(), QR_OFFLINE_RETRY_MS);
    return () => window.clearInterval(id);
  }, [offline, load]);

  const retry = async () => {
    setRetrying(true);
    await load();
    setRetrying(false);
  };

  const start = async () => {
    setBusy(true);
    setExpired(false);
    since.current = Date.now();
    try {
      setSt(await api<QrState>("/messaging/whatsapp-qr/start", { method: "POST" }));
      setFailed(false);
    } catch (e) {
      toast(errorText(e), "error");
      await load();
    } finally {
      setBusy(false);
    }
  };
  const unlink = async () => {
    try {
      setSt(await api<QrState>("/messaging/whatsapp-qr", { method: "DELETE" }));
      toast(t("unlinked"));
    } catch (e) {
      toast(errorText(e), "error");
    }
  };

  if (!st && !failed)
    return (
      <div className="flex items-center gap-2 rounded-xl bg-surface-muted px-3 py-3 text-sm text-muted">
        <Loader2 className="size-4 animate-spin" aria-hidden /> {t("checking")}
      </div>
    );
  if (st?.status === "unavailable") return null;

  return (
    <section aria-labelledby="wa-qr-title" className="flex flex-col gap-3 rounded-2xl border border-border p-4">
      <div className="flex items-center justify-between gap-3">
        <h3 id="wa-qr-title" className="flex items-center gap-2 text-sm font-semibold">
          <QrCode className="size-4 text-accent" aria-hidden /> {t("title")}
        </h3>
        {st?.status === "connected" && !offline && <StatusDot status="green" label={t("linked")} />}
      </div>

      {offline ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl bg-warning-soft px-3 py-2.5 text-sm">
          <WifiOff className="size-4 shrink-0 text-warning" aria-hidden />
          <span className="min-w-0 flex-1 basis-40">
            {t("offline")}
            {st?.phone ? (
              <span className="text-muted">
                {" "}
                · {t("lastLinked")} <Phone value={st.phone} />
              </span>
            ) : null}
          </span>
          <Button type="button" size="sm" variant="secondary" onClick={() => void retry()} loading={retrying}>
            {!retrying && <RefreshCw />} {t("retry")}
          </Button>
        </div>
      ) : st?.status === "connected" ? (
        <div className="flex items-center justify-between gap-3 rounded-xl bg-success-soft px-3 py-2.5">
          <span className="flex min-w-0 items-center gap-2 text-sm">
            <CheckCircle2 className="size-4 shrink-0 text-success" aria-hidden />
            <Smartphone className="size-4 shrink-0 text-muted" aria-hidden />
            <span className="font-medium">{st.phone ? <Phone value={st.phone} /> : t("linked")}</span>
            {st.name ? <span className="truncate text-muted">· {st.name}</span> : null}
          </span>
          {canAdmin && (
            <ConfirmButton size="icon" variant="ghost" onConfirm={unlink} aria-label={t("unlink")} title={t("unlink")}>
              <Unlink />
            </ConfirmButton>
          )}
        </div>
      ) : st?.status === "qr" && st.qr && !expired ? (
        <div className="flex flex-col items-center gap-3 sm:flex-row sm:items-start">
          {/* eslint-disable-next-line @next/next/no-img-element -- a data: URL the bridge makes, refreshed every few seconds */}
          <img src={st.qr} alt={t("qrAlt")} width={208} height={208} className="size-52 shrink-0 rounded-xl bg-white p-2" />
          <ol className="flex list-decimal flex-col gap-1.5 ps-5 text-sm text-muted">
            <li>{t("step1")}</li>
            <li>{t("step2")}</li>
            <li>{t("step3")}</li>
            <li className="list-none pt-1 text-xs text-subtle">{t("refreshes")}</li>
          </ol>
        </div>
      ) : st?.status === "connecting" && !expired ? (
        <p className="flex items-center gap-2 text-sm text-muted">
          <Loader2 className="size-4 animate-spin" aria-hidden /> {t("connecting")}
        </p>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="min-w-0 flex-1 basis-48 text-sm text-muted">{expired ? t("expired") : t("body")}</p>
          {canAdmin ? (
            <Button type="button" size="sm" onClick={start} loading={busy}>
              <QrCode /> {expired ? t("newCode") : t("start")}
            </Button>
          ) : (
            <span className="text-xs text-subtle">{t("adminOnly")}</span>
          )}
        </div>
      )}
    </section>
  );
}
